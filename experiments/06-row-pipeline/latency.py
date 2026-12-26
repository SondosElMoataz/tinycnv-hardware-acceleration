# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "try to move data closer ... try to pipeine" (idea 4 of docs/refs/ideas.md: row-tile pipelining between layers)
"""Latency of one image when stages pass rows instead of whole images, from Timeloop's per-row cycles.

    uv run --locked --extra cpu python experiments/06-row-pipeline/latency.py experiments/06-row-pipeline/config.yaml

Rows are pooled output rows: Conv1 makes 16, Conv2 8, Conv3 4. Pooled row r of a 3x3 convolution with
2x2 pooling needs input rows 2r-1 .. 2r+2, so it can start when the previous stage has finished row 2r+2
(or its last row). FC1 adds each Conv3 row's 256 inputs to its partial sums as the row arrives; FC2 runs at
the end. Throughput does not change (still the slowest stage per image); only latency and buffers do.
Writes results/latency.csv and results/latency.png.
"""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import yaml

cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
out = Path(cfg["output"])
df = pd.read_csv(out / "results.csv").dropna(subset=["cycles"]).set_index(["layer", "tile"]).cycles
fc2 = 4  # experiment 04, FC2 on 16x16
stages = [("Conv1", df["conv1b", "row"], 16), ("Conv2", df["conv2", "row"], 8), ("Conv3", df["conv3", "row"], 4),
          ("FC1", df["fc1", "fc1_row"], 4)]
whole = {"Conv1": df["conv1b", "image"], "Conv2": df["conv2", "image"], "Conv3": df["conv3", "image"],
         "FC1": df["fc1", "image"] + fc2}

# Row pipeline: finish[s][r] = time stage s finishes its row r.
finish, spans = [], []
for s, (name, per_row, rows) in enumerate(stages):
    times, t = [], 0
    for r in range(rows):
        need = 0 if s == 0 else finish[-1][r if name == "FC1" else min(2 * r + 2, len(finish[-1]) - 1)]
        start = max(t, need)
        t = start + per_row
        times.append(t)
        spans.append((name, start, per_row))
    finish.append(times)
row_latency = finish[-1][-1] + fc2
image_latency = sum(whole.values())
interval = max(whole.values())

# Inter-layer buffer: whole image (two copies, one written while the other is read) against a few rows.
fmap = {"Conv2": (16, 16, 16), "Conv3": (32, 8, 8), "FC1": (64, 4, 4)}  # channels, rows, columns of its input
table = pd.DataFrame([{"stage": name, "row_cycles": per_row, "rows": rows, "image_cycles": whole[name],
                       "rows_x_row_cycles": per_row * rows} for name, per_row, rows in stages])
table["input_codes_image"] = table.stage.map(lambda s: 2 * fmap[s][0] * fmap[s][1] * fmap[s][2] if s in fmap else 0)
table["input_codes_rows"] = table.stage.map(lambda s: fmap[s][0] * 6 * fmap[s][2] if s in fmap and s != "FC1" else 0)
table.to_csv(out / "latency.csv", index=False)
summary = pd.DataFrame([{"clock_mhz": f, "interval": interval, "images_per_s": round(f * 1e6 / interval),
                         "latency_image_us": round(image_latency / f, 2), "latency_rows_us": round(row_latency / f, 2)}
                        for f in (100, 200, 300)])
summary.to_csv(out / "summary.csv", index=False)
print(table.to_string(), summary.to_string(), sep="\n\n")

fig, ax = plt.subplots(figsize=(8, 2.6))
colors = {"Conv1": "#257de0", "Conv2": "#f47230", "Conv3": "#7b3fd0", "FC1": "#008a17"}
names = [name for name, *_ in stages]
for name, start, length in spans:
    ax.barh(names.index(name), length, left=start, color=colors[name], edgecolor="white", linewidth=0.5)
t = 0
for name in names:  # whole-image pipeline: each stage waits for the previous one to finish the image
    ax.plot([t, t + whole[name]], [names.index(name) + 0.42] * 2, color="#888888", lw=2)
    t += whole[name]
ax.axvline(row_latency, color="#008a17", ls=":", lw=1)
ax.axvline(image_latency, color="#d03b3b", ls=":", lw=1)
ax.text(row_latency, -0.7, f" rows: {row_latency:,.0f}", color="#008a17", fontsize=8)
ax.text(image_latency, -0.7, f" whole images: {image_latency:,.0f}", color="#d03b3b", fontsize=8)
ax.set_yticks(range(len(names)), names)
ax.invert_yaxis()
ax.set_xlabel("cycles from the first input row (bars: one row each; grey: whole-image pipeline)")
fig.tight_layout()
fig.savefig(out / "latency.png", dpi=150)
