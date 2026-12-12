#!/usr/bin/env python3
"""Check TinyCNV layer files against the course specification and, optionally, Timeloop outputs.

Expected shapes come from the course specification, Section 2.1. MACs and tensor sizes are derived
independently of the YAML files and compared with them. With --runs, every Timeloop run must report
the same MAC count and MainMemory tensor sizes.

Variant layer files are checked against the layer they re-express: <layer>_m2d (FC output neurons split
into M x Q) keeps every count, and conv1_rgb8 (8-bit input as two 4-bit nibbles) doubles MACs and input
codes.
"""

import argparse
import re
import sys
from pathlib import Path

# name: (C_in, H_in, W_in, M_out, kernel); 3x3 convolutions use pad 1, stride 1. FC layers are 1x1.
SPEC = {
    "conv1": (3, 32, 32, 16, 3),
    "conv2": (16, 16, 16, 32, 3),
    "conv3": (32, 8, 8, 64, 3),
    "fc1": (64 * 4 * 4, 1, 1, 64, 1),
    "fc2": (64, 1, 1, 10, 1),
}
TOTAL_MACS = 2_867_840
VARIANTS = {"conv1_rgb8": ("conv1", 2), "fc1_m2d": ("fc1", 1), "fc2_m2d": ("fc2", 1)}  # (layer, nibbles)


def expected(layer):
    layer, nibbles = VARIANTS.get(layer, (layer, 1))
    c, h, w, m, k = SPEC[layer]
    pad = k // 2
    return {
        "macs": nibbles * c * m * h * w * k * k,
        "Weights": c * m * k * k,
        "Inputs": nibbles * c * (h + 2 * pad) * (w + 2 * pad),  # padded window, as Timeloop counts it
        "Outputs": m * h * w,
    }


def from_problem(path):
    inst = dict(re.findall(r"\b([A-Z]\w*): (\d+)", path.read_text().split("instance:", 1)[1]))
    d = {k: int(v) for k, v in inst.items()}
    b = d.get("B", 1)
    if "FC-M2D" in path.read_text():  # Q is an output-neuron axis: it indexes Weights, not Inputs
        return {
            "macs": d["C"] * d["M"] * d["Q"] * d["N"],
            "Weights": d["C"] * d["M"] * d["Q"],
            "Inputs": d["N"] * d["C"],
            "Outputs": d["N"] * d["M"] * d["Q"],
        }
    return {
        "macs": b * d["C"] * d["M"] * d["P"] * d["Q"] * d["R"] * d["S"] * d["N"],
        "Weights": d["C"] * d["M"] * d["R"] * d["S"],
        "Inputs": b * d["N"] * d["C"] * (d["P"] + d["R"] - 1) * (d["Q"] + d["S"] - 1),
        "Outputs": d["N"] * d["M"] * d["P"] * d["Q"],
    }


def from_stats(path):
    text = path.read_text()
    out = {"macs": int(re.search(r"Computes \(total\)\s*:\s*(\d+)", text).group(1))}
    main = text.split("=== MainMemory ===", 1)[1].split("\nLevel ", 1)[0]
    for ds in ("Weights", "Inputs", "Outputs"):
        out[ds] = int(re.search(rf"{ds}:\n\s*Partition size\s*:\s*\d+\n\s*Utilized capacity\s*:\s*(\d+)", main).group(1))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=Path, nargs="*", default=[],
                        help="directories containing <dataflow>/<layer>/ Timeloop runs")
    args = parser.parse_args()
    prob_dir = Path(__file__).resolve().parent.parent / "prob"
    failures = 0

    total = sum(expected(layer)["macs"] for layer in SPEC)
    print(f"total MACs {total:,} (expected {TOTAL_MACS:,})")
    failures += total != TOTAL_MACS
    for layer in [*SPEC, *VARIANTS]:
        want, got = expected(layer), from_problem(prob_dir / f"{layer}.yaml")
        status = "ok" if want == got else f"MISMATCH {got}"
        failures += want != got
        print(f"{layer}: MACs {want['macs']:,}  W {want['Weights']:,}  I {want['Inputs']:,}  O {want['Outputs']:,}  {status}")

    for runs in args.runs:
        for stats in sorted(runs.glob("*/*/timeloop-*.stats.txt")):
            got = from_stats(stats)
            ok = got == expected(stats.parent.name)
            failures += not ok
            print(f"{stats.parent.relative_to(runs.parent)}: {'ok' if ok else f'MISMATCH {got}'}")

    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
