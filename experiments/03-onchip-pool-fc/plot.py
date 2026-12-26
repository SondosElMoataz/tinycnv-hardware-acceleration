# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "start expr03 ... wait for expr03 to finish" (charts of experiment 03 from results/results.csv)
"""Charts of experiment 03.

cycles.png   cycles per image of every layer against OnChip banks; one line per array, one style per batch
network.png  whole network (Conv1..FC2) cycles per image for every array x banks x batch; best green, worst red
"""

from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

here = Path(__file__).parent
df = pd.read_csv(here / "results" / "results.csv").dropna(subset=["cycles"])
df["per_image"] = df["cycles"] / df["batch"]
layers = ["conv1", "conv2", "conv3", "fc1", "fc2"]
colors = {"16x32": "#257de0", "32x32": "#7b3fd0", "48x32": "#f47230"}
styles = {1: "-", 4: "--", 16: ":"}
good, bad = "#008a17", "#d03b3b"
plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.titlelocation": "left",
                     "font.size": 9, "axes.edgecolor": "#bbbbbb"})

fig, axes = plt.subplots(1, len(layers), figsize=(16, 3.4))
for ax, layer in zip(axes, layers):
    for (array, batch), group in df[df.layer == layer].groupby(["array", "batch"]):
        group = group.sort_values("banks")
        ax.plot(group.banks, group.per_image, styles[batch], color=colors[array], marker="o", ms=4,
                lw=2, label=f"{array} N={batch}")
    ax.set(xscale="log", yscale="log", title=layer, xlabel="OnChip banks")
    ax.set_xticks([4, 16, 64], ["4", "16", "64"])
    ax.xaxis.set_minor_locator(plt.NullLocator())
axes[0].set_ylabel("cycles per image")
axes[-1].legend(fontsize=7, frameon=False, loc="upper left", bbox_to_anchor=(1, 1))
fig.tight_layout()
fig.savefig(here / "results" / "cycles.png", dpi=150)

# Whole network: only design points with all five layers.
net = df.groupby(["array", "banks", "batch"]).agg(per_image=("per_image", "sum"), n=("layer", "nunique"))
net = net[net.n == len(layers)].per_image.sort_values()
fig, ax = plt.subplots(figsize=(7, 0.28 * len(net) + 1))
labels = [f"{a} {b} banks N={n}" for a, b, n in net.index]
ax.barh(labels, net.values, color=[colors[a] for a, _, _ in net.index], height=0.7)
for y, value in enumerate(net.values):
    ax.text(value, y, f" {value:,.0f}", va="center", fontsize=8)
ax.invert_yaxis()
ax.set_xlabel("cycles per image, Conv1 to FC2")
for tick, color in ((ax.get_yticklabels()[0], good), (ax.get_yticklabels()[-1], bad)):
    tick.set(color=color, fontweight="bold")
fig.tight_layout()
fig.savefig(here / "results" / "network.png", dpi=150)
