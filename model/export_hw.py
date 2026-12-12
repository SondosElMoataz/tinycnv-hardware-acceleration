"""Export integer weights, thresholds and golden vectors for the RTL.

Vectors come from the integer-only reference on fixed CIFAR-10 test images.
File formats are described in README.md of the output folder.
"""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch

from model.data import build_cifar10_datasets
from model.integer_reference import CHECKPOINT, NAMES, IntegerTinyCNV, load_reference


def write_hex(path, values, digits):
    np.savetxt(path, values.flatten().numpy(), fmt=f"%0{digits}x")


def weight_words(weights):
    # One nibble per array row. Pad the last group of FC2 to eight rows.
    matrix = weights.flatten(1)
    matrix = torch.nn.functional.pad(matrix, (0, 0, 0, -len(matrix) % 8))
    shifts = 4 * torch.arange(8).view(1, 8, 1)
    return ((matrix.reshape(-1, 8, matrix.size(1)) & 15) << shifts).sum(1).flatten()


def write_rtl_vectors(out, integer, pixels):
    out.mkdir(parents=True, exist_ok=True)
    trace = integer.forward(pixels)

    weights = [fold.weight_codes for fold in integer.folds] + [integer.fc2_codes]
    for name, w in zip(NAMES + ["fc2"], weights):
        write_hex(out / f"{name}_weights.mem", w & 15, 1)
    write_hex(out / "weights.hex", torch.cat([weight_words(w) for w in weights]), 8)

    tables = [torch.cat((f.thresholds, (f.directions < 0)[:, None]), dim=1) for f in integer.folds]
    write_hex(out / "thresholds.hex", torch.cat(tables) & 0xFFFFFFFF, 8)

    # {32-bit sum, 4-bit code} for every output; fc2 has no code
    expected = [(trace[name].sums & 0xFFFFFFFF) << 4 | trace[name].codes for name in NAMES]
    expected.append((trace["fc2"].sums & 0xFFFFFFFF) << 4)
    outputs = [trace[name].outputs for name in NAMES]
    for i in range(len(pixels)):
        write_hex(out / f"{i}_pixels.hex", pixels[i].long(), 2)
        write_hex(out / f"{i}_expected.hex", torch.cat([e[i].flatten() for e in expected]), 9)
        write_hex(out / f"{i}_outputs.hex", torch.cat([o[i].flatten() for o in outputs]), 1)
    return trace


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/seed42-v1/hw"))
    parser.add_argument("--images", type=int, default=16)
    args = parser.parse_args()

    model, checkpoint = load_reference()
    integer = IntegerTinyCNV(model)
    seed = checkpoint["training_config"]["seed"]
    test = build_cifar10_datasets(args.data_root, config=checkpoint["data_config"], seed=seed)["test"]
    images = [test[i] for i in range(args.images)]
    pixels = torch.stack([torch.round(x * 255).to(torch.uint8) for x, _ in images])
    trace = write_rtl_vectors(args.output, integer, pixels)

    logits = trace["fc2"].sums
    files = sorted(p for p in args.output.iterdir() if p.suffix in (".hex", ".mem"))
    manifest = {
        "checkpoint": str(CHECKPOINT),
        "checkpoint_sha256": hashlib.sha256(CHECKPOINT.read_bytes()).hexdigest(),
        "test_indices": list(range(args.images)),
        "labels": [label for _, label in images],
        "predictions": logits.argmax(1).tolist(),
        "integer_logits": logits.tolist(),
        "input_scale": integer.folds[0].input_scale.item(),
        "activation_scales": {name: f.output_scale.item() for name, f in zip(NAMES, integer.folds)},
        "weight_scales": {name: f.weight_scale.item() for name, f in zip(NAMES, integer.folds)},
        "logit_scale": integer.logit_scale,
        "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
    }
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote {len(files)} files to {args.output}")


if __name__ == "__main__":
    main()
