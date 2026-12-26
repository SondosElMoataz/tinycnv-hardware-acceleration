# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "multiple pe arrays for different functions eg. convolutions, diff imgs ... current status also continue on expirements"
"""Best pipeline when a stage may hold several arrays, each on its own image (from Timeloop per-layer cycles).

    uv run --locked --extra cpu python experiments/07-replicated-arrays/replicas.py experiments/07-replicated-arrays/config.yaml

A stage with arrays of c1, c2, ... cycles per image finishes 1/c1 + 1/c2 + ... images per cycle, so its
interval is 1 / (sum of 1/ci). Throughput = the longest stage interval. For every stage all multisets of up to
max_copies candidate arrays are listed; for each budget the smallest interval whose cheapest stages fit is kept.
Writes results/replicas.csv and results/replicas.png.
"""

import itertools
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import yaml

cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
out = Path(cfg["output"])
out.mkdir(parents=True, exist_ok=True)
df = pd.concat([pd.read_csv(t) for t in cfg["tables"]]).dropna(subset=["cycles"])
df["pack"] = df["pack"].fillna(1).astype(int) if "pack" in df else 1
df["layer"] = df.layer.replace("conv1b", "conv1")
df["dsp"] = [int(r) * int(c) for r, c in df.array.str.split("x")]
df["name"] = df.array + " p" + df.pack.astype(str)
df["cycles"] = df.cycles / df.batch
df = df.sort_values("cycles").drop_duplicates(["layer", "name"])
df.loc[df.layer == "fc1", "cycles"] += cfg["fc2_cycles"]
layers = {"conv1": "Conv1", "conv2": "Conv2", "conv3": "Conv3", "fc1": "FC"}

rows, colors = [], ["#257de0", "#f47230", "#7b3fd0", "#008a17"]
for budget, packs in itertools.product(cfg["budgets"], cfg["packs"]):
    options = {}  # stage -> list of (interval, dsp, names)
    for layer in layers:
        pool = df[(df.layer == layer) & df.pack.isin(packs)][["name", "dsp", "cycles"]].itertuples(index=False)
        pool = list(pool)
        options[layer] = [(1 / sum(1 / a.cycles for a in combo), sum(a.dsp for a in combo), " + ".join(a.name for a in combo))
                          for k in range(1, cfg["max_copies"] + 1) for combo in itertools.combinations_with_replacement(pool, k)]
    best = None
    for target in sorted({o[0] for layer in layers for o in options[layer]}):
        picks = {layer: min((o for o in options[layer] if o[0] <= target), key=lambda o: o[1], default=None)
                 for layer in layers}
        if all(picks.values()) and sum(p[1] for p in picks.values()) <= budget:
            best = picks
            break
    if best:
        interval = max(p[0] for p in best.values())
        rows.append({"budget": budget, "packs": "/".join(map(str, packs)), "interval": round(interval, 1),
                     "images_per_s": round(cfg["clock_mhz"] * 1e6 / interval), "dsp": sum(p[1] for p in best.values()),
                     **{f"{layers[l]}_arrays": p[2] for l, p in best.items()},
                     **{f"{layers[l]}_interval": round(p[0], 1) for l, p in best.items()}})
table = pd.DataFrame(rows)
table.to_csv(out / "replicas.csv", index=False)
print(table.to_string())

fig, ax = plt.subplots(figsize=(8.5, 0.75 * len(table) + 1))
for y, row in enumerate(table.to_dict("records")):
    for i, name in enumerate(layers.values()):
        ax.barh(y + i * 0.2 - 0.3, row[f"{name}_interval"], height=0.18, color=colors[i], label=name if y == 0 else None)
        ax.text(row[f"{name}_interval"], y + i * 0.2 - 0.3, f" {row[f'{name}_arrays']}", va="center", fontsize=7)
ax.set_yticks(range(len(table)), [f"{r['budget']:,} DSPs, pack {r['packs']}\n{r['dsp']:,} used, {r['images_per_s']:,} img/s"
                                  for r in table.to_dict("records")])
ax.invert_yaxis()
ax.set_xlabel("cycles per image of each stage (several arrays per stage share its images)")
ax.legend(frameon=False, fontsize=8, loc="lower right")
fig.tight_layout()
fig.savefig(out / "replicas.png", dpi=150)
