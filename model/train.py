import argparse
import importlib.metadata
import json
import os
import platform
import random
from contextlib import nullcontext
from pathlib import Path

import numpy as np
import torch
import yaml
from torch import nn
from torch.utils.data import DataLoader, Subset

from model.data import build_cifar10_datasets, load_data_config
from model.quantized import QuantTinyCNV
from model.tinycnv import TinyCNV, load_model_config


def load_training_config(path=None):
    if path is None:
        path = Path(__file__).resolve().parents[1] / "configs" / "train.yaml"
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def seed_everything(seed):
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.benchmark = False


def seed_worker(worker_id):
    seed = torch.initial_seed() % 2**32
    random.seed(seed)
    np.random.seed(seed)


def make_loaders(datasets, config):
    """Build training/validation loaders; test data is intentionally excluded."""
    if config["batch_size"] < 2:
        raise ValueError("Training batch size must be at least two for BatchNorm1d.")
    return {
        split: DataLoader(
            datasets[split],
            batch_size=config["batch_size"],
            shuffle=split == "train",
            drop_last=split == "train",
            num_workers=config["num_workers"],
            worker_init_fn=seed_worker,
            generator=torch.Generator().manual_seed(config["seed"] + offset),
        )
        for offset, split in enumerate(("train", "validation"))
    }


def create_optimizer_and_scheduler(model, config):
    options = dict(config["optimizer"])
    optimizer_class = {"sgd": torch.optim.SGD, "adamw": torch.optim.AdamW}[
        options.pop("name")
    ]
    optimizer = optimizer_class(model.parameters(), **options)
    options = dict(config["scheduler"])
    name = options.pop("name")
    if name == "cosine":
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
            optimizer, T_max=config["epochs"], **options
        )
    elif name == "step":
        scheduler = torch.optim.lr_scheduler.StepLR(optimizer, **options)
    else:
        raise ValueError(f"Unknown scheduler: {name}")
    return optimizer, scheduler


def run_epoch(model, loader, *, device="cpu", optimizer=None):
    training = optimizer is not None
    model.train(training)
    loss_total, correct, samples = 0.0, 0, 0
    with nullcontext() if training else torch.inference_mode():
        for inputs, labels in loader:
            inputs, labels = inputs.to(device), labels.to(device)
            if training:
                optimizer.zero_grad(set_to_none=True)
            logits = model(inputs)
            loss = nn.functional.cross_entropy(logits, labels, reduction="sum")
            if training:
                (loss / labels.numel()).backward()
                optimizer.step()
            loss_total += loss.detach().item()
            correct += (logits.argmax(1) == labels).sum().item()
            samples += labels.numel()
    if not samples:
        raise ValueError("Cannot evaluate or train with an empty loader.")
    return {
        "loss": loss_total / samples,
        "accuracy": correct / samples,
        "samples": samples,
    }


def _rng_state(device):
    numpy_state = np.random.get_state()
    return {
        "python": random.getstate(),
        "numpy": (
            numpy_state[0],
            numpy_state[1].tolist(),
            int(numpy_state[2]),
            int(numpy_state[3]),
            float(numpy_state[4]),
        ),
        "torch": torch.get_rng_state(),
        "cuda": torch.cuda.get_rng_state_all() if device.type == "cuda" else None,
    }


def _restore_rng(state):
    random.setstate(state["python"])
    name, keys, position, has_gauss, cached = state["numpy"]
    np.random.set_state(
        (name, np.asarray(keys, dtype=np.uint32), position, has_gauss, cached)
    )
    torch.set_rng_state(state["torch"])
    if state["cuda"] is not None:
        torch.cuda.set_rng_state_all(state["cuda"])


def _save_checkpoint(state, path):
    temporary = path.with_suffix(".pt.tmp")
    torch.save(state, temporary)
    temporary.replace(path)


def fit(
    model,
    loaders,
    config,
    output_dir,
    *,
    device="cpu",
    resume=None,
    max_epochs=None,
    data_config=None,
):
    """Train with loaders from make_loaders; resume only at epoch boundaries.

    max_epochs bounds this invocation without changing the configured schedule.
    Resume requires the same inputs, configuration, device type and versions.
    Workers are recreated each epoch; no persistent or mid-epoch worker state
    is claimed reproducible.
    """
    device, output_dir = torch.device(device), Path(output_dir)
    if config["epochs"] < 1 or (max_epochs is not None and max_epochs < 1):
        raise ValueError("Epoch counts must be positive.")
    if resume is None and (output_dir / "last.pt").exists():
        raise ValueError(
            "Output already contains a run; use resume or another directory."
        )
    if (
        resume is not None
        and Path(resume).resolve() != (output_dir / "last.pt").resolve()
    ):
        raise ValueError("Resume must use last.pt in the same output directory.")
    versions = {
        "python": platform.python_version(),
        **{
            name: importlib.metadata.version(name)
            for name in ("torch", "torchvision", "brevitas", "numpy")
        },
    }
    splits = {
        name: {
            "samples": len(loader.dataset),
            "indices": list(loader.dataset.indices)
            if isinstance(loader.dataset, Subset)
            else None,
        }
        for name, loader in loaders.items()
    }
    model.to(device)
    start, best_accuracy, history = 0, -1.0, []
    checkpoint = None
    if resume is not None:
        checkpoint = torch.load(resume, map_location="cpu", weights_only=True)
        if (
            checkpoint["training_config"] != config
            or checkpoint["model_config"] != model.config
            or checkpoint["data_config"] != data_config
            or checkpoint["splits"] != splits
            or checkpoint["model_class"] != type(model).__name__
        ):
            raise ValueError(
                "Resume configuration, model or data split does not match."
            )
        if (
            checkpoint["versions"] != versions
            or checkpoint["device_type"] != device.type
        ):
            raise ValueError(
                "Resume requires matching software versions and device type."
            )
        model.load_state_dict(checkpoint["model"])
        start, best_accuracy, history = (
            checkpoint["epoch"],
            checkpoint["best_accuracy"],
            checkpoint["history"],
        )
        for name, loader in loaders.items():
            loader.generator.set_state(checkpoint["loader_rng"][name])
        _restore_rng(checkpoint["rng"])
    # Brevitas recreates quantizer parameters on load; bind the optimizer afterward.
    optimizer, scheduler = create_optimizer_and_scheduler(model, config)
    if checkpoint is not None:
        optimizer.load_state_dict(checkpoint["optimizer"])
        scheduler.load_state_dict(checkpoint["scheduler"])
    output_dir.mkdir(parents=True, exist_ok=True)
    end = (
        config["epochs"]
        if max_epochs is None
        else min(config["epochs"], start + max_epochs)
    )
    for epoch in range(start, end):
        learning_rate = optimizer.param_groups[0]["lr"]
        training = run_epoch(
            model, loaders["train"], device=device, optimizer=optimizer
        )
        validation = run_epoch(model, loaders["validation"], device=device)
        history.append(
            {
                "epoch": epoch + 1,
                "lr": learning_rate,
                "train": training,
                "validation": validation,
            }
        )
        improved = validation["accuracy"] > best_accuracy
        if improved:
            best_accuracy = validation["accuracy"]
        scheduler.step()
        checkpoint = {
            "epoch": epoch + 1,
            "model_class": type(model).__name__,
            "model": model.state_dict(),
            "optimizer": optimizer.state_dict(),
            "scheduler": scheduler.state_dict(),
            "best_accuracy": best_accuracy,
            "history": history,
            "training_config": config,
            "model_config": model.config,
            "data_config": data_config,
            "splits": splits,
            "versions": versions,
            "device_type": device.type,
            "rng": _rng_state(device),
            "loader_rng": {
                name: loader.generator.get_state() for name, loader in loaders.items()
            },
        }
        if improved:
            _save_checkpoint(checkpoint, output_dir / "best.pt")
        _save_checkpoint(checkpoint, output_dir / "last.pt")
        (output_dir / "history.json").write_text(
            json.dumps(history, indent=2) + "\n", encoding="utf-8"
        )
    return history


def main():
    parser = argparse.ArgumentParser(description="Train FP32 or W4A4 TinyCNV.")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--data-config", type=Path)
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", choices=("fp32", "qat"), default="fp32")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--resume", type=Path)
    parser.add_argument("--fp32-checkpoint", type=Path)
    parser.add_argument("--max-epochs", type=int)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    if args.fp32_checkpoint and (args.model != "qat" or args.resume):
        parser.error("--fp32-checkpoint is only for a new QAT run, not resume.")
    if args.model == "qat" and not (args.fp32_checkpoint or args.resume):
        parser.error("QAT requires --fp32-checkpoint or --resume.")
    config, data_config = (
        load_training_config(args.config),
        load_data_config(args.data_config),
    )
    seed_everything(config["seed"])
    source = args.resume or args.fp32_checkpoint
    checkpoint = (
        torch.load(source, map_location="cpu", weights_only=True) if source else None
    )
    model_config = checkpoint["model_config"] if checkpoint else load_model_config()
    if checkpoint is None:
        model_config["seed"] = config["seed"]
    if args.fp32_checkpoint:
        if checkpoint["model_class"] != "TinyCNV":
            raise ValueError("QAT initialization requires an FP32 TinyCNV checkpoint.")
        reference = TinyCNV(model_config)
        reference.load_state_dict(checkpoint["model"])
        model = QuantTinyCNV.from_fp32(reference)
    else:
        model = {"fp32": TinyCNV, "qat": QuantTinyCNV}[args.model](model_config)
    datasets = build_cifar10_datasets(
        args.data_root, config=data_config, seed=config["seed"], download=args.download
    )
    history = fit(
        model,
        make_loaders(datasets, config),
        config,
        args.output,
        device=args.device,
        resume=args.resume,
        max_epochs=args.max_epochs,
        data_config=data_config,
    )
    print(json.dumps(history[-1], indent=2))


if __name__ == "__main__":
    main()
