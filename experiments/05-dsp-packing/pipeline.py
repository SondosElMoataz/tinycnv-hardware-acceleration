# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "dsp packing ... try to benfit from w4a4 foreach conv except conv1" (pipeline under a DSP budget)
"""Experiment 04's pipeline choice, now with packed PEs: a PE is one DSP doing `pack` MACs.

    uv run --locked --extra cpu python experiments/05-dsp-packing/pipeline.py experiments/05-dsp-packing/config.yaml

Candidates per stage: experiment 04 (pack 1) and experiment 05 (pack 2, 4). Conv1 comes only from experiment 04.
FC2 runs after FC1 on the FC array; it takes 1 to 4 cycles, so its slowest experiment 04 time is added.
For each DSP budget the choice with the shortest slowest stage wins. Writes results/pipeline.csv, pipeline.png.
"""

import itertools
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import yaml

cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
out = Path(cfg["output"])
df = pd.concat([pd.read_csv("experiments/04-layer-pipeline/results/results.csv").assign(pack=1),
                pd.read_csv(out / "results.csv")]).dropna(subset=["cycles"])
df["layer"] = df.layer.replace("conv1b", "conv1")
df["dsp"] = [int(r) * int(c) for r, c in df.array.str.split("x")]
df["macs_hw"] = df.dsp * df.pack
df["name"] = df.array + " p" + df.pack.astype(str)
df["per_image"] = df.cycles / df.batch
best = df.sort_values("per_image").drop_duplicates(["layer", "name"])
fc2 = best[best.layer == "fc2"].per_image.max()
stages = {layer: best[best.layer == layer] for layer in ("conv1", "conv2", "conv3")}
stages["fc"] = best[best.layer == "fc1"].assign(per_image=lambda d: d.per_image + fc2)

rows = []
for choice in itertools.product(*(s[["name", "dsp", "macs_hw", "per_image"]].itertuples(index=False)
                                  for s in stages.values())):
    rows.append({**{f"{n}_array": c.name for n, c in zip(stages, choice)},
                 **{f"{n}_cycles": c.per_image for n, c in zip(stages, choice)},
                 "dsp": sum(c.dsp for c in choice), "macs": sum(c.macs_hw for c in choice),
                 "interval": max(c.per_image for c in choice), "latency": sum(c.per_image for c in choice)})
options = pd.DataFrame(rows)
picked = []
for budget in cfg.get("budgets", [1260, 2520]):
    for packs in ([1], [1, 2], [1, 2, 4]):  # without packing, with 2, with up to 4 MACs per DSP
        ok = options[[all(int(a.split(" p")[1]) in packs for a in r)
                      for r in options[[f"{n}_array" for n in stages]].values]]
        fit = ok[ok.dsp <= budget].sort_values(["interval", "dsp", "latency"])
        if len(fit):
            picked.append({"budget": budget, "max_pack": max(packs), **fit.iloc[0].to_dict()})
picked = pd.DataFrame(picked)
picked["images_per_s"] = (cfg["clock_mhz"] * 1e6 / picked.interval).round()
picked.to_csv(out / "pipeline.csv", index=False)
print(picked.to_string())

fig, ax = plt.subplots(figsize=(7.5, 0.7 * len(picked) + 1))
colors = ["#257de0", "#f47230", "#7b3fd0", "#008a17"]
for y, row in enumerate(picked.to_dict("records")):
    for i, name in enumerate(stages):
        ax.barh(y + i * 0.2 - 0.3, row[f"{name}_cycles"], height=0.18, color=colors[i], label=name if y == 0 else None)
        ax.text(row[f"{name}_cycles"], y + i * 0.2 - 0.3, f" {row[f'{name}_array']}", va="center", fontsize=7)
ax.set_yticks(range(len(picked)), [f"{b:,} DSPs, pack <= {p}\n{d:,} used, {i:,.0f} img/s"
                                   for b, p, d, i in zip(picked.budget, picked.max_pack, picked.dsp, picked.images_per_s)])
ax.invert_yaxis()
ax.set_xlabel("cycles per image of each stage (slowest stage sets the throughput)")
ax.legend(frameon=False, fontsize=8, loc="lower right")
fig.tight_layout()
fig.savefig(out / "pipeline.png", dpi=150)
