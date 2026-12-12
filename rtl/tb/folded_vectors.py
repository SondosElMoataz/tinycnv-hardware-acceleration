"""Build activation-only boundary cases from the retained W4A4 checkpoint."""

import argparse
import hashlib
import json
from pathlib import Path

import torch

from model.data import build_cifar10_datasets
from model.folding import _accumulate, fold_batchnorm
from model.quantized import QuantTinyCNV


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path)
    args = parser.parse_args()
    torch.set_num_threads(2)
    path = Path("artifacts/seed42-v1/w4a4/best.pt")
    audit = json.loads(Path("results/seed42-v1/bn-folding.json").read_text())
    if hashlib.sha256(path.read_bytes()).hexdigest() != audit["checkpoint_sha256"]:
        raise ValueError("Checkpoint differs from the folding audit")
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    model = QuantTinyCNV(checkpoint["model_config"])
    model.load_state_dict(checkpoint["model"])
    model.eval()
    values = None
    if args.data_root:
        dataset = build_cifar10_datasets(
            args.data_root,
            config=checkpoint["data_config"],
            seed=checkpoint["training_config"]["seed"],
        )["validation"]
        indices = audit["validation_indices"]
        if dataset.indices[: len(indices)] != indices:
            raise ValueError("Validation indices differ from the folding audit")
        pixels = torch.stack([dataset[i][0] for i in range(len(indices))])
        values = model.input_quant(pixels)
    f = model.features
    stages = [
        ("conv1", f.conv1, f.bn1, f.relu1),
        ("conv2", f.conv2, f.bn2, f.relu2),
        ("conv3", f.conv3, f.bn3, f.relu3),
        ("fc1", model.fc1, model.bn4, model.relu4),
    ]
    input_scale = model.input_quant.act_quant.scale()
    lines = []
    for name, layer, bn, relu in stages:
        output_scale = relu.act_quant.scale()
        fold = fold_batchnorm(
            layer, bn, input_scale, output_scale, 255 if name == "conv1" else 15
        )
        input_scale = output_scale
        # Probe both sides of every transition, respecting the channel bounds.
        bounds = fold.bounds
        edges = fold.thresholds.T * fold.directions
        sums = torch.cat(
            [edges - 1, edges, edges + 1, torch.stack([-bounds, bounds * 0, bounds])]
        ).clamp(-bounds, bounds)
        codes = fold.codes(sums)
        if values is not None:
            if name == "fc1":
                values = model.flatten(values)
            inputs = torch.round(values.double() / fold.input_scale).long()
            accum = _accumulate(inputs, fold.weight_codes)
            actual = relu(bn(layer(values)))
            expected = torch.round(actual.double() / fold.output_scale).long()
            if expected.numel() != audit["stages"][name]["elements"]:
                raise ValueError(f"Unexpected activation count for {name}")
            # Preserve every spatial position, including repeated sums.
            real_sums = accum.movedim(1, 0).reshape(len(bounds), -1)
            real_codes = expected.movedim(1, 0).reshape(len(bounds), -1)
            values = (
                torch.nn.functional.max_pool2d(actual, 2) if name != "fc1" else actual
            )
        total = 0
        for ch, thresholds in enumerate(fold.thresholds.tolist()):
            cases = sorted(
                set(zip(sums[:, ch].tolist(), codes[:, ch].tolist(), strict=True))
            )
            if values is not None:
                cases.extend(
                    zip(real_sums[ch].tolist(), real_codes[ch].tolist(), strict=True)
                )
            total += len(cases)
            lines.append(f"{int(fold.directions[ch] < 0)} {len(cases)}")
            lines.append(" ".join(map(str, thresholds)))
            lines.extend(f"{value} {code}" for value, code in cases)
        print(name, len(bounds), "channels,", total, "cases")
    dest = Path("build/folded_activation.txt")
    dest.parent.mkdir(exist_ok=True)
    dest.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
