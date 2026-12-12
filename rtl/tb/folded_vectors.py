"""Build component and full-network simulation fixtures from the retained W4A4 checkpoint."""

import argparse
import hashlib
import json
from pathlib import Path

import torch

from model.data import build_cifar10_datasets
from model.export_hw import write_rtl_vectors
from model.integer_reference import CHECKPOINT, IntegerTinyCNV, load_reference


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path)
    args = parser.parse_args()
    torch.set_num_threads(2)
    audit = json.loads(Path("results/seed42-v1/bn-folding.json").read_text())
    if hashlib.sha256(CHECKPOINT.read_bytes()).hexdigest() != audit["checkpoint_sha256"]:
        raise ValueError("Checkpoint differs from the folding audit")
    model, checkpoint = load_reference()
    integer = IntegerTinyCNV(model)
    trace = None
    if args.data_root:
        dataset = build_cifar10_datasets(
            args.data_root,
            config=checkpoint["data_config"],
            seed=checkpoint["training_config"]["seed"],
        )["validation"]
        indices = audit["validation_indices"]
        if dataset.indices[: len(indices)] != indices:
            raise ValueError("Validation indices differ from the folding audit")
        pixels = torch.stack([torch.round(dataset[i][0] * 255).to(torch.uint8) for i in range(len(indices))])
        trace = write_rtl_vectors(Path("build/rtl"), integer, pixels)
        inputs = pixels.long()

    lines, pe_lines = [], []
    names = ("conv1", "conv2", "conv3", "fc1")
    for name, fold in zip(names, integer.folds, strict=True):
        # Probe both sides of every transition, respecting the channel bounds.
        bounds = fold.bounds
        edges = fold.thresholds.T * fold.directions
        sums = torch.cat(
            [edges - 1, edges, edges + 1, torch.stack([-bounds, bounds * 0, bounds])]
        ).clamp(-bounds, bounds)
        codes = fold.codes(sums)
        if trace is not None:
            stage = trace[name]
            if name == "fc1":
                inputs = inputs.flatten(1)
            else:
                padded = torch.nn.functional.pad(inputs, (1, 1, 1, 1))
            # One dot product per channel. Cycle through the audit images.
            for ch, weights in enumerate(fold.weight_codes):
                sample = ch % len(inputs)
                if name == "fc1":
                    operands = inputs[sample]
                    target = stage.sums[sample, ch]
                else:
                    # Include padded corners and interior positions.
                    row = ch % stage.sums.size(2)
                    col = ch % stage.sums.size(3)
                    operands = padded[sample, :, row : row + 3, col : col + 3]
                    target = stage.sums[sample, ch, row, col]
                pe_lines.append(f"{weights.numel()} {target.item()}")
                pairs = zip(operands.flatten().tolist(), weights.flatten().tolist(), strict=True)
                pe_lines.extend(f"{x} {w}" for x, w in pairs)
            # Preserve every spatial position, including repeated sums.
            real_sums = stage.sums.movedim(1, 0).reshape(len(bounds), -1)
            real_codes = stage.codes.movedim(1, 0).reshape(len(bounds), -1)
            inputs = stage.outputs
        total = 0
        for ch, thresholds in enumerate(fold.thresholds.tolist()):
            cases = sorted(set(zip(sums[:, ch].tolist(), codes[:, ch].tolist(), strict=True)))
            if trace is not None:
                cases.extend(zip(real_sums[ch].tolist(), real_codes[ch].tolist(), strict=True))
            total += len(cases)
            lines.append(f"{int(fold.directions[ch] < 0)} {len(cases)}")
            lines.append(" ".join(map(str, thresholds)))
            lines.extend(f"{value} {code}" for value, code in cases)
        print(name, len(bounds), "channels,", total, "cases")
    dest = Path("build/folded_activation.txt")
    dest.parent.mkdir(exist_ok=True)
    if pe_lines:
        dest.with_name("pe_vectors.txt").write_text("\n".join(pe_lines) + "\n")
    dest.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
