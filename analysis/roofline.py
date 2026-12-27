"""Roofline of the five TinyCNV layers on the NVIDIA T4, one panel per format.

Operational intensities (ops per compulsory byte) come from the hand-written
workload analysis in docs/first-milestone/assets/workload_analysis.pdf.
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

BANDWIDTH = 320  # GB/s
# name, peak GOPS, color, marker
FORMATS = [
    ("FP32", 8_100, "#257de0", "o"),
    ("INT8", 130_000, "#f47230", "s"),
    ("INT4 (W4A4)", 260_000, "#00b894", "^"),
]
LAYERS = ["Conv1", "Conv2", "Conv3", "FC1", "FC2"]
INTENSITY = {
    "FP32": [29.10, 54.86, 27.43, 0.49, 0.45],
    "INT8": [116.41, 219.43, 109.71, 1.97, 1.72],
    "INT4 (W4A4)": [165.81, 438.86, 219.43, 3.93, 3.27],
}
# label offsets (points) so close pairs (Conv1/Conv3, FC1/FC2) do not collide
OFFSETS = {"Conv1": (-8, 6), "Conv2": (8, -14), "Conv3": (6, -12), "FC1": (6, -12), "FC2": (-8, 6)}


COLUMN_OFFSETS = {"C1": (-4, -2), "C2": (-4, 5), "C3": (4, -8), "F1": (4, -7), "F2": (-3, 2)}


def draw(out, column=False):
    """column: the size of one paper column, so that its text prints at 7-8 pt; C is Conv and F is FC."""
    fig, axes = plt.subplots(1, 3, figsize=(3.5, 1.9) if column else (10, 3.6), dpi=600 if column else 200, sharey=True)
    x = np.logspace(-2 if column else -1, 4, 400)
    for ax, (name, peak, color, marker) in zip(axes, FORMATS):
        ridge = peak / BANDWIDTH
        ax.plot(x[x <= ridge], x[x <= ridge] * BANDWIDTH, color="#9c9c9c", lw=2)
        ax.plot([ridge, x[-1]], [peak, peak], color=color, lw=2)
        ax.axvline(ridge, color="#d0d0d0", lw=0.8, ls="--")
        ax.text(0.97, 0.05, f"peak {peak / 1000:g} TOPS\nridge {ridge:.0f} ops/B",
                transform=ax.transAxes, ha="right", va="bottom", fontsize=7 if column else 8, color="#191919")

        oi = np.array(INTENSITY[name])
        perf = np.minimum(peak, oi * BANDWIDTH)
        ax.scatter(oi, perf, s=14 if column else 42, color=color, marker=marker, edgecolor="white",
                   linewidth=0.5 if column else 1.5, zorder=3)
        for layer, a, p in zip(LAYERS, oi, perf):
            dx, dy = OFFSETS[layer]
            if name == "FP32" and layer == "Conv2":
                dx, dy = 6, 6  # on the roof here, so label above it
            if column:
                layer = layer[0] + layer[-1]
                dx, dy = (dx * 0.5, dy * 0.6) if name == "FP32" and layer[0] == "C" else COLUMN_OFFSETS[layer]
            ax.annotate(layer, (a, p), xytext=(dx, dy), textcoords="offset points",
                        ha="left" if dx > 0 else "right", fontsize=7 if column else 7.5, color="#191919")

        ax.set_title(name, fontsize=8 if column else 10)
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlim(0.02 if column else 0.1, 1e4)
        ax.set_ylim(1 if column else 20, 1e6)
        if not column:
            ax.set_xlabel("Operational intensity (ops / byte)", fontsize=8)
        ax.grid(True, which="major", color="#e6e6e6", lw=0.6)
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(labelsize=7 if column else 7.5)
        if column:
            ax.set_xticks([1, 100, 10_000])
    axes[0].set_ylabel("Attainable GOPS" if column else "Attainable performance (GOPS)", fontsize=8)
    if column:
        fig.supxlabel("Operational intensity (ops / byte)", fontsize=8, y=0.03)
        fig.tight_layout(pad=0.3, w_pad=0.4)
    else:
        fig.suptitle("TinyCNV layers on the T4 roofline (320 GB/s memory bandwidth)", fontsize=10)
        fig.tight_layout()
    fig.savefig(out)
    print(f"wrote {out}")


# Column version: Claude Opus 5.6 (claude-opus-5-6). Prompt: "Improve Fig. 2 label readability."
draw(Path("docs/first-milestone/assets/roofline.png"))
draw(Path("docs/paper/figures/roofline_t4.png"), column=True)
