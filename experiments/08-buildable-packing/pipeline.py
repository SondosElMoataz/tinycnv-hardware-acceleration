# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes setup 08, try both ... did we start putting all layers in one chip or still assuming each has its own full chip"
"""Best whole-chip pipeline with buildable packing, for unsigned and centred activations.

    uv run --locked --extra cpu python experiments/08-buildable-packing/pipeline.py experiments/08-buildable-packing/pipeline.yaml

Like experiment 07, a stage may hold up to max_copies arrays (interval = 1 / sum of 1/cycles). The sum over all
stages and copies must fit the chip in DSPs, BRAM36 and LUTs (thresholds + unpacking of packed sums).
Unpacking: a packed field holds at most `chain` products, so a 2x2 array unpacks dsp x 4 / chain lanes per
cycle (RS rounds chain down to whole filter rows). LUTRAM of the register files is reported, not limited
(Timeloop sizes them at depth 32; the mappings use 3 to 94 % of that). Writes results/pipeline.csv.
"""

import itertools
import sys
from pathlib import Path

import pandas as pd
import yaml

cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
frames = []
for kind, table in cfg["tables"].items():
    d = pd.read_csv(table).dropna(subset=["cycles"])
    if kind == "p2":
        d = d[d["pack"] == 2]
    d["kind"] = d["lanes"] if kind == "2x2" else kind
    frames.append(d)
df = pd.concat(frames)
df["layer"] = df.layer.replace("conv1b", "conv1")
df["dsp"] = [int(r) * int(c) for r, c in df.array.str.split("x")]
df["cycles"] = df.cycles / df.batch
df.loc[df.layer == "fc1", "cycles"] += cfg["fc2_cycles"]
df = df[df.layer != "fc2"].sort_values("cycles").drop_duplicates(["layer", "array", "kind"])
df["name"] = df.array + " " + df.kind
fields = {"p1": 1, "p2": 2, "m2b2": 2, "m2q2": 4, "m2n2": 4}  # packed fields per DSP
layers = {"conv1": "Conv1", "conv2": "Conv2", "conv3": "Conv3", "fc1": "FC"}

rows = []
for signs, chain in cfg["chain"].items():
    n = df.kind.map(lambda k: chain if k in ("m2q2", "m2n2") else 30000)
    n = (n // df.dataflow.map(cfg["step"]) * df.dataflow.map(cfg["step"])).clip(upper=df.layer.map(cfg["products"]))
    unpack = (df.dsp * df.kind.map(fields) / n * cfg["lut_per_unpack"]).where(df.kind != "p1", 0)
    df["lut"] = df.threshold_lut + unpack.round()
    options = {}  # stage -> (interval, dsp, bram36, lut, lutram, names)
    for layer in layers:
        pool = list(df[df.layer == layer][["name", "dsp", "bram36", "lut", "lutram", "cycles"]].itertuples(index=False))
        options[layer] = [(1 / sum(1 / a.cycles for a in c), *(sum(getattr(a, k) for a in c) for k in
                           ("dsp", "bram36", "lut", "lutram")), " + ".join(a.name for a in c))
                          for k in range(1, cfg["max_copies"] + 1) for c in itertools.combinations_with_replacement(pool, k)]
    for target in sorted({o[0] for layer in layers for o in options[layer]}):
        picks = {l: min((o for o in options[l] if o[0] <= target), key=lambda o: o[1], default=None) for l in layers}
        if not all(picks.values()):
            continue
        total = [sum(p[i] for p in picks.values()) for i in (1, 2, 3, 4)]
        if all(t <= cfg["chip"][k] for t, k in zip(total, ("dsp", "bram36", "lut"))):
            interval = max(p[0] for p in picks.values())
            rows.append({"activations": signs, "chain": chain, "interval": round(interval, 1),
                         "images_per_s": round(cfg["clock_mhz"] * 1e6 / interval), "dsp": total[0], "bram36": total[1],
                         "lut": total[2], "lutram_rf": total[3],
                         **{f"{layers[l]}_arrays": p[5] for l, p in picks.items()},
                         **{f"{layers[l]}_interval": round(p[0], 1) for l, p in picks.items()},
                         **{f"{layers[l]}_lut": p[3] for l, p in picks.items()}})
            break
table = pd.DataFrame(rows)
table.to_csv(Path(cfg["output"]) / "pipeline.csv", index=False)
print(table.T.to_string())
