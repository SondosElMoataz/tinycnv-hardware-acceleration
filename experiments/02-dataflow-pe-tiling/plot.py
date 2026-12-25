# AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "the plots should be inside exprs/{name}/plot.py as it will differ foreach expr"
"""Heatmaps of array size x strips for each layer and dataflow, one PNG per pass and metric."""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

results = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "results"
table = pd.read_csv(results / "results.csv").dropna(subset=["cycles"])
arrays = ["8x8", "16x16", "32x32"]
metrics = {"utilization": ("PE utilization", "{:.2f}"),
           "latency_ms": ("Latency (ms)", "{:.3f}"),
           "energy": ("Energy (million relative units)", "{:.2f}")}

for name, data in table.groupby("pass"):
    for metric, (title, fmt) in metrics.items():
        layers, dataflows = data["layer"].unique(), ["os", "rs"]
        fig, axes = plt.subplots(len(layers), 2, figsize=(8, 2.6 * len(layers) + 0.6), squeeze=False,
                                 layout="constrained")
        for row, layer in zip(axes, layers):
            part = data[data["layer"] == layer]
            values = part[metric] / (1e6 if metric == "energy" else 1)
            low, high = (0, 1) if metric == "utilization" else (0, values.max())  # one scale per layer
            for ax, dataflow in zip(row, dataflows):
                grid = part.assign(value=values)[part["dataflow"] == dataflow].pivot(
                    index="array", columns="strips", values="value").reindex(index=arrays, columns=[1, 2, 4, 8])
                ax.pcolormesh(grid, cmap="Blues", vmin=low, vmax=high, edgecolors="white", linewidth=2)
                for y, line in enumerate(grid.to_numpy()):
                    for x, value in enumerate(line):
                        text = "-" if pd.isna(value) else fmt.format(value)
                        ax.text(x + 0.5, y + 0.5, text, ha="center", va="center",
                                color="white" if value > 0.6 * high else "#222222")
                ax.set_xticks([0.5, 1.5, 2.5, 3.5], grid.columns)
                ax.set_yticks([0.5, 1.5, 2.5], arrays)
                ax.invert_yaxis()
                ax.tick_params(length=0)
                ax.spines[:].set_visible(False)
                ax.set_title(f"{layer}, {dataflow.upper()}", loc="left", fontsize=10)
                ax.set_xlabel("Strips per output image")
                ax.set_ylabel("Array")
        fig.suptitle(f"{title}, {name} pass: darker is higher, scale shared within each layer", fontsize=11)
        fig.savefig(results / f"{name}_{metric}.png", dpi=150)
