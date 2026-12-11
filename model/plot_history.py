import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def main():
    parser = argparse.ArgumentParser(
        description="Plot recorded training/validation curves."
    )
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    history = json.loads(args.history.read_text(encoding="utf-8"))
    figure, axes = plt.subplots(1, 2, figsize=(10, 3.6), layout="constrained")
    epochs = [row["epoch"] for row in history]
    for split in ("train", "validation"):
        axes[0].plot(epochs, [row[split]["loss"] for row in history], label=split)
        axes[1].plot(
            epochs, [100 * row[split]["accuracy"] for row in history], label=split
        )
    for axis, label in zip(axes, ("Cross-entropy loss", "Accuracy (%)"), strict=True):
        axis.set(xlabel="Epoch", ylabel=label)
        axis.grid(alpha=0.25)
        axis.legend()
    best = max(history, key=lambda row: row["validation"]["accuracy"])
    for axis in axes:
        axis.axvline(best["epoch"], color="gray", linestyle=":", alpha=0.7)
    figure.suptitle(
        f"{args.history.parent.name.upper()} — best validation epoch {best['epoch']}"
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(args.output, dpi=160)
    plt.close(figure)


if __name__ == "__main__":
    main()
