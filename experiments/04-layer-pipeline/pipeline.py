# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "try to pipeine ... multiple pe arrays for different functions eg. convolutions, diff imgs"
"""Pick one array per pipeline stage under a PE budget, from the per-layer Timeloop searches.

    uv run --locked --extra cpu python experiments/04-layer-pipeline/pipeline.py experiments/04-layer-pipeline/config.yaml

Stages: Conv1 | Conv2 | Conv3 | FC1+FC2 (one array runs both FC layers back to back). Each stage works on a
different image at the same time, so a new image finishes every max(stage cycles) cycles (throughput), and
one image takes the sum of the stage cycles (latency). For each budget the choice with the shortest slowest
stage wins (ties: fewer PEs). Writes results/pipeline.csv and results/pipeline.png.
"""

import itertools
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import yaml

cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
out = Path(cfg["output"])
df = pd.read_csv(out / "results.csv").dropna(subset=["cycles"])
df["pes"] = [int(r) * int(c) for r, c in df.array.str.split("x")]
df["per_image"] = df.cycles / df.batch
best = df.sort_values("per_image").drop_duplicates(["layer", "array"])  # best dataflow/batch per layer x array

best = best.assign(layer=best.layer.replace("conv1b", "conv1"))  # Conv1 with halves side by side or in turn
best = best.sort_values("per_image").drop_duplicates(["layer", "array"])
stages = {"conv1": best[best.layer == "conv1"], "conv2": best[best.layer == "conv2"],
          "conv3": best[best.layer == "conv3"]}
fc = best[best.layer == "fc1"].merge(best[best.layer == "fc2"], on="array", suffixes=("", "_fc2"))
fc["per_image"] += fc["per_image_fc2"]
stages["fc"] = fc
budgets = cfg.get("budgets", [2048, 2520, 5040, 10080])

rows = []
for choice in itertools.product(*(s[["array", "pes", "per_image"]].itertuples(index=False) for s in stages.values())):
    rows.append({**{f"{name}_array": c.array for name, c in zip(stages, choice)},
                 **{f"{name}_cycles": c.per_image for name, c in zip(stages, choice)},
                 "pes": sum(c.pes for c in choice), "interval": max(c.per_image for c in choice),
                 "latency": sum(c.per_image for c in choice)})
options = pd.DataFrame(rows)
picked = []
for budget in budgets:
    fit = options[options.pes <= budget].sort_values(["interval", "pes", "latency"])
    if len(fit):
        picked.append({"budget": budget, **fit.iloc[0].to_dict()})
picked = pd.DataFrame(picked)
picked["images_per_s"] = (cfg["clock_mhz"] * 1e6 / picked.interval).round()
picked.to_csv(out / "pipeline.csv", index=False)
print(picked.to_string())

fig, ax = plt.subplots(figsize=(7, 0.6 * len(picked) + 1))
names = list(stages)
colors = ["#257de0", "#f47230", "#7b3fd0", "#008a17"]
for y, row in enumerate(picked.itertuples()):
    for i, name in enumerate(names):
        ax.barh(y + i * 0.2 - 0.3, getattr(row, f"{name}_cycles"), height=0.18, color=colors[i],
                label=name if y == 0 else None)
        ax.text(getattr(row, f"{name}_cycles"), y + i * 0.2 - 0.3, f" {getattr(row, f'{name}_array')}",
                va="center", fontsize=7)
ax.set_yticks(range(len(picked)), [f"{b:,} PEs\n{p:,.0f} used" for b, p in zip(picked.budget, picked.pes)])
ax.invert_yaxis()
ax.set_xlabel("cycles per image of each stage (slowest stage sets the throughput)")
ax.legend(frameon=False, fontsize=8, loc="lower right")
fig.tight_layout()
fig.savefig(out / "pipeline.png", dpi=150)
