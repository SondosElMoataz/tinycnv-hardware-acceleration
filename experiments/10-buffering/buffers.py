# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "expr10 will be advanced buffering ... yes start"
"""BRAM36 and latency of experiment 09's pipeline under four buffering schemes.

    uv run --locked --extra cpu python experiments/10-buffering/buffers.py experiments/10-buffering/config.yaml

A buffer needs max(capacity / 36 Kbit, read bits per cycle / 72) BRAM36: block RAM gives 72 bits per port, so
wide reads cost blocks even when the data is small. Writes use the second port. Latency: each stage passes
pooled rows on as soon as they are done (experiment 06); a stage split by images works on one image per copy at
the copy's pace. Writes results/buffers.csv and results/summary.csv.
"""

import math
import re
import sys
from pathlib import Path

import pandas as pd
import yaml

cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
out = Path(cfg["output"])
out.mkdir(parents=True, exist_ok=True)


def onchip(path):
    """OnChip reads (codes) and capacity of Inputs and Weights, and the cycles, from a Timeloop stats file."""
    text = Path(path).read_text()
    block = text.split("=== OnChip ===")[1].split("=== ")[0]
    get = lambda space, key: int(re.search(rf"{space}:\s*\n(?:.*\n)*?\s*{key}\s*:\s*(\d+)", block).group(1))
    cycles = int(re.search(r"Cycles\s*:\s*(\d+)", text.split("Summary Stats")[1]).group(1))
    return {space: {"reads": get(space, r"Scalar reads \(per-instance\)"), "size": get(space, "Utilized capacity")}
            for space in ("Inputs", "Weights")}, cycles


def blocks(bits, read_bits):
    return max(math.ceil(bits / cfg["bram"]["bits"]), math.ceil(read_bits / cfg["bram"]["port_bits"]))


stages = {}
for name, s in cfg["stages"].items():
    c, h, w, b = s["input"]
    s = {**s, "batch": s.get("batch", 1), "row_bits": c * w * b}
    s["image_bits"] = s["row_bits"] * h * s["batch"]
    s["by_rows"] = s["rows"] % s["copies"] == 0
    if "stats" in s:  # DSP array: inputs and weights come from its OnChip buffer
        spaces, cycles = onchip(s["stats"])
        s["read_bits"] = spaces["Inputs"]["reads"] * 4 / cycles
        s["weight_bits"], s["weight_read_bits"] = spaces["Weights"]["size"] * 4, spaces["Weights"]["reads"] * 4 / cycles
    stages[name] = s

rows, summary = [], []
for i, scheme in enumerate(cfg["schemes"]):
    by_rows = i >= 1  # from "line buffers" on, stages whose rows divide by their copies split rows
    for name, s in stages.items():
        k, h = s["copies"], s["input"][1]
        if by_rows and s["by_rows"]:  # one ring of input rows shared by all copies, read by all at once
            ring = min(4 * k + 2, 2 * h)  # rows read now (2k+2) and rows being written for the next step (2k)
            act = blocks(ring * s["row_bits"], k * s["read_bits"])
            layout = f"{ring}-row ring shared by {k} copies"
        elif i >= 2:  # split by images: this image, plus the first rows of the next one
            bits = s["image_bits"] + cfg["window_rows"] * s["row_bits"] * s["batch"]
            act, layout = k * blocks(bits, s["read_bits"]), f"{k} x (image + {cfg['window_rows']} rows)"
        else:
            act, layout = k * blocks(2 * s["image_bits"], s["read_bits"]), f"{k} x 2 images"
        weights = 0
        if "weight_bits" in s:
            shared = i >= 3
            weights = (1 if shared else k) * blocks(s["weight_bits"], s["weight_read_bits"])
        rows.append({"scheme": scheme, "stage": name, "copies": k, "split": "rows" if by_rows and s["by_rows"] else "images",
                     "activations": layout, "act_bram36": act, "weight_bram36": weights,
                     "read_bits_per_cycle": round(s["read_bits"], 1), "weight_read_bits": round(s.get("weight_read_bits", 0), 1)})

    # Latency of one image: row hand-over, rows timed at each copy's pace.
    t_prev, wait = None, 0
    for name, s in stages.items():
        split = by_rows and s["by_rows"]
        per_row = s["cycles"] / s["batch"] / s["rows"] / (s["copies"] if split else 1)
        if i >= 3 and not split:
            wait += (s["copies"] - 1) * cfg["interval"]  # lock-step copies start together
        if s["batch"] > 1:
            wait += cfg["interval"]  # waits for the second image of its batch
        times, t = [], 0
        for r in range(s["rows"]):
            need = 0 if t_prev is None else t_prev[r if name == "fc1" else min(2 * r + 2, len(t_prev) - 1)]
            t = max(t, need) + per_row
            times.append(t)
        t_prev = times
    if i == 0:  # ping-pong hands over whole images
        latency = sum(s["cycles"] / s["batch"] for s in stages.values()) + cfg["interval"]
    else:
        latency = t_prev[-1] + wait
    part = pd.DataFrame(rows[-len(stages):])
    summary.append({"scheme": scheme, "idea": cfg["schemes"][scheme], "bram36": int(part.act_bram36.sum() + part.weight_bram36.sum()),
                    "act_bram36": int(part.act_bram36.sum()), "weight_bram36": int(part.weight_bram36.sum()),
                    "latency_cycles": round(latency), "latency_us": round(latency / cfg["clock_mhz"], 2)})

pd.DataFrame(rows).to_csv(out / "buffers.csv", index=False)
pd.DataFrame(summary).to_csv(out / "summary.csv", index=False)
print(pd.DataFrame(rows).to_string(), "\n")
print(pd.DataFrame(summary).drop(columns="idea").to_string())
