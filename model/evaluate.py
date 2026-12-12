import argparse
import hashlib
import importlib.metadata
import json
import platform
from pathlib import Path

import torch
from torch.utils.data import DataLoader

from model.data import build_cifar10_datasets
from model.quantized import QuantTinyCNV
from model.tinycnv import TinyCNV
from model.train import run_epoch, seed_everything


def load_model(path, device):
    """Load a saved TinyCNV or QuantTinyCNV checkpoint in eval mode; returns (model, checkpoint)."""
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    model = {"TinyCNV": TinyCNV, "QuantTinyCNV": QuantTinyCNV}[checkpoint["model_class"]](checkpoint["model_config"])
    model.load_state_dict(checkpoint["model"])
    return model.eval().to(device), checkpoint


def main():
    parser = argparse.ArgumentParser(
        description="Evaluate a selected checkpoint on CIFAR-10 test data."
    )
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--batch-size", type=int, default=64)
    args = parser.parse_args()
    if args.output.exists():
        parser.error(
            "Choose a new output file to preserve previous evaluation results."
        )
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    seed_everything(checkpoint["training_config"]["seed"])
    dataset = build_cifar10_datasets(
        args.data_root,
        config=checkpoint["data_config"],
        seed=checkpoint["training_config"]["seed"],
    )["test"]
    loader = DataLoader(dataset, batch_size=args.batch_size, shuffle=False)

    def evaluate():
        return run_epoch(load_model(args.checkpoint, args.device)[0], loader, device=args.device)

    metrics = evaluate()
    if evaluate() != metrics:
        raise RuntimeError("Checkpoint reload did not reproduce test metrics exactly.")
    with args.checkpoint.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    report = {
        "checkpoint": str(args.checkpoint.resolve()),
        "checkpoint_sha256": digest,
        "model_class": checkpoint["model_class"],
        "epoch": checkpoint["epoch"],
        "device": args.device,
        "batch_size": args.batch_size,
        "test": metrics,
        "reload_exact": True,
        "meets_78_percent": metrics["accuracy"] >= 0.78,
        "versions": {
            "python": platform.python_version(),
            **{
                name: importlib.metadata.version(name)
                for name in ("torch", "torchvision", "brevitas", "numpy")
            },
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
