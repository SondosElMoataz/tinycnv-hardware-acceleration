import argparse
import hashlib
import json
import math
from copy import deepcopy
from pathlib import Path

import torch
from brevitas.proxy.quant_proxy import QuantProxyFromInjector
from torch.utils.data import Subset

from model.data import build_cifar10_datasets, load_data_config
from model.quantized import QuantTinyCNV
from model.tinycnv import TinyCNV
from model.train import (
    fit,
    load_training_config,
    make_loaders,
    run_epoch,
    seed_everything,
)


def verify_checkpoints(model, output, validation_loader, expected_metrics, device):
    inputs, _ = next(iter(validation_loader))
    with torch.inference_mode():
        expected_logits = model(inputs.to(device))
    saved = {}
    best_model = None
    for filename in ("best.pt", "last.pt"):
        path = output / filename
        checkpoint = torch.load(path, map_location="cpu", weights_only=True)
        restored = type(model)(checkpoint["model_config"])
        restored.load_state_dict(checkpoint["model"])
        restored.to(device).eval()
        with torch.inference_mode():
            torch.testing.assert_close(
                restored(inputs.to(device)), expected_logits, rtol=0, atol=0
            )
        metrics = run_epoch(restored, validation_loader, device=device)
        assert metrics == expected_metrics
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        saved[filename] = {
            "sha256": digest,
            "validation": metrics,
            "reload_exact": True,
        }
        if filename == "best.pt":
            best_model = restored
    return saved, best_model


def main():
    parser = argparse.ArgumentParser(
        description="One-epoch real CIFAR-10 integration smoke."
    )
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument(
        "--output", type=Path, default=Path("checkpoints/cifar10-cpu-smoke")
    )
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error(
            "Choose a new output directory to preserve previous smoke artifacts."
        )
    torch.set_num_threads(2)
    config = load_training_config()
    config.update(epochs=1, batch_size=8, num_workers=0)
    seed_everything(config["seed"])
    data_config = load_data_config()
    full = build_cifar10_datasets(
        args.data_root, config=data_config, seed=config["seed"], download=args.download
    )
    datasets = {
        split: Subset(full[split].dataset, full[split].indices[:count])
        for split, count in (("train", 32), ("validation", 16))
    }
    report = {
        "purpose": "Real-data integration smoke, not an accuracy baseline",
        "seed": config["seed"],
        "device": args.device,
        "cpu_threads": 2,
        "train_indices": datasets["train"].indices,
        "validation_indices": datasets["validation"].indices,
        "models": {},
    }
    model = TinyCNV()
    reference = None
    for name in ("fp32", "w4a4"):
        run_config = deepcopy(config)
        if name == "w4a4":
            model = QuantTinyCNV.from_fp32(reference)
            for key, value in reference.state_dict().items():
                torch.testing.assert_close(
                    model.state_dict()[key], value, rtol=0, atol=0
                )
            # Check transfer independently of the intentional fake-quantization error.
            proxies = [
                module
                for module in model.modules()
                if isinstance(module, QuantProxyFromInjector)
            ]
            flags = [proxy.disable_quant for proxy in proxies]
            for proxy in proxies:
                proxy.disable_quant = True
            inputs, _ = next(iter(make_loaders(datasets, config)["validation"]))
            inputs = inputs.to(args.device)
            with torch.inference_mode():
                torch.testing.assert_close(
                    model(inputs), reference(inputs), rtol=0, atol=0
                )
            for proxy, flag in zip(proxies, flags, strict=True):
                proxy.disable_quant = flag
            report["fp32_transfer_exact"] = True
            report["disabled_quantizer_logits_exact"] = True
            run_config["optimizer"]["lr"] = 0.001
        loaders = make_loaders(datasets, run_config)
        before = model.features.conv1.weight.detach().clone()
        output = args.output / name
        history = fit(
            model,
            loaders,
            run_config,
            output,
            device=args.device,
            data_config=data_config,
        )
        metrics = history[-1]
        assert (
            metrics["train"]["samples"] == 32 and metrics["validation"]["samples"] == 16
        )
        assert math.isfinite(metrics["train"]["loss"]) and math.isfinite(
            metrics["validation"]["loss"]
        )
        assert not torch.equal(before.cpu(), model.features.conv1.weight.detach().cpu())
        saved, restored = verify_checkpoints(
            model, output, loaders["validation"], metrics["validation"], args.device
        )
        if name == "fp32":
            reference = restored
        report["models"][name] = {
            "epoch": metrics,
            "weights_updated": True,
            "checkpoints": saved,
        }
        print(
            f"{name}: training, validation, weight update and best/last reload passed",
            flush=True,
        )
    checkpoint = torch.load(args.output / "fp32" / "last.pt", weights_only=True)
    report["versions"] = checkpoint["versions"]
    (args.output / "summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
