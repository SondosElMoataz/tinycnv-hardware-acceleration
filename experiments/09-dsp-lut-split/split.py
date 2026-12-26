# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "let's think of DSPs, and LUTS how to distribute both on layers the best way ... yes do expr09 vivado is available"
"""Share the ZU9EG's DSPs and LUTs between the pipeline stages; shortest interval per scenario.

    uv run --locked --extra cpu python experiments/09-dsp-lut-split/split.py experiments/09-dsp-lut-split/config.yaml

A stage is up to 3 of experiment 08's DSP arrays (centred activations) plus LUT blocks measured by synth.py:
  generic: n blocks of `lanes` MACs on any weights -> n * lanes / macs images per cycle
  const:   k copies of the layer with its weights wired in -> k / positions images per cycle
Every part works on its own images, so a stage's rate is the sum of its parts' rates. LUT blocks also need
one threshold unit per output per cycle and BRAM ports for their inputs. For each interval T the cheapest
mix per stage is found, then the stages are combined over the DSP budget (min LUTs). Writes results/split.csv.
"""

import itertools
import math
import re
import sys
from pathlib import Path

import pandas as pd
import yaml

cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
dcfg = yaml.safe_load(Path(cfg["dsp_table"]).read_text())
out = Path(cfg["output"]).parent

# Vivado results of the LUT blocks.
blocks = {}
for top, spec in cfg["blocks"].items():
    report = Path(cfg["output"]) / top / "utilization.rpt"
    if report.exists():
        lut = int(re.search(r"\|\s*CLB LUTs\*?\s*\|\s*(\d+)", report.read_text()).group(1))
        ff = int(re.search(r"\|\s*CLB Registers\s*\|\s*(\d+)", report.read_text()).group(1))
        wns = float((Path(cfg["output"]) / top / "wns.txt").read_text())
        macs = spec.get("lanes") or len((Path(cfg["weights"].format(layer=spec["layer"]))).read_text().split())
        blocks[top] = {"lut": lut, "ff": ff, "wns_ns": wns, "macs_per_cycle": macs, "lut_per_mac": round(lut / macs, 2)}
print(pd.DataFrame(blocks).T.to_string(), "\n")
pd.DataFrame(blocks).T.to_csv(out / "blocks.csv")

# Experiment 08's DSP arrays: cycles per image, DSPs, BRAM36, LUTs (thresholds + unpacking, centred: chain 15).
frames = []
for kind, table in dcfg["tables"].items():
    d = pd.read_csv(table).dropna(subset=["cycles"])
    d = d[d["pack"] == 2] if kind == "p2" else d
    d["kind"] = d["lanes"] if kind == "2x2" else kind
    frames.append(d)
df = pd.concat(frames)
df["layer"] = df.layer.replace("conv1b", "conv1")
df = df[df.layer != "fc2"]
df["dsp"] = [int(r) * int(c) for r, c in df.array.str.split("x")]
df["cycles"] = df.cycles / df.batch + (df.layer == "fc1") * dcfg["fc2_cycles"]
df = df.sort_values("cycles").drop_duplicates(["layer", "array", "kind"])
fields = {"p1": 1, "p2": 2, "m2b2": 2, "m2q2": 4, "m2n2": 4}
step = df.dataflow.map(dcfg["step"])
n = df.kind.map(lambda k: dcfg["chain"]["centred"] if k in ("m2q2", "m2n2") else 30000)
n = (n // step * step).clip(upper=df.layer.map(dcfg["products"]))
df["lut"] = df.threshold_lut + (df.dsp * df.kind.map(fields) / n * dcfg["lut_per_unpack"]).where(df.kind != "p1", 0)
df["name"] = df.array + " " + df.kind

lut_budget = cfg["chip"]["lut"] * cfg["lut_fill"]
combos = {}  # layer -> [(rate, dsp, lut, bram, name)], including no DSP array at all
for layer in cfg["layers"]:
    pool = list(df[df.layer == layer][["name", "dsp", "lut", "bram36", "cycles"]].itertuples(index=False))
    combos[layer] = [(0.0, 0, 0, 0, "")] + [
        (sum(1 / a.cycles for a in c), sum(a.dsp for a in c), sum(a.lut for a in c), sum(a.bram36 for a in c),
         " + ".join(a.name for a in c)) for k in (1, 2, 3) for c in itertools.combinations_with_replacement(pool, k)]


def stage_options(layer, T, use):
    """Cheapest (dsp, lut, bram, description) mixes that reach 1/T images per cycle."""
    spec, opts = cfg["layers"][layer], []
    for rate, dsp, lut, bram, name in combos[layer]:
        need = 1 / T - rate
        if need <= 1e-12:
            opts.append((dsp, lut, bram, name))
            continue
        outputs = math.ceil(need * spec["positions"] * spec["outputs"]) * cfg["threshold_lut"]
        if "generic" in use and spec["generic"] in blocks:
            b = blocks[spec["generic"]]
            count = math.ceil(need * spec["macs"] / b["macs_per_cycle"])
            a_bits = cfg["blocks"][spec["generic"]]["a_bits"]
            opts.append((dsp, lut + count * b["lut"] + outputs, bram + count * math.ceil(b["macs_per_cycle"] * (a_bits + 4) / 72),
                         f"{name} + {count} x {spec['generic']}".strip(" +")))
        if "const" in use and spec.get("const") in blocks:
            b = blocks[spec["const"]]
            count = math.ceil(need * spec["positions"])
            opts.append((dsp, lut + count * b["lut"] + outputs, bram + count * math.ceil(spec["window_bits"] / 72),
                         f"{name} + {count} x {spec['const']}".strip(" +")))
    return opts


def best(T, use):
    """Fewest LUTs over all stages within the DSP and BRAM budget, or None."""
    states = {0: (0, 0, ())}  # dsp -> (lut, bram, picks)
    for layer in cfg["layers"]:
        nxt, cheapest = {}, {}
        for option in stage_options(layer, T, use):  # keep the fewest LUTs per DSP count
            if option[1] < cheapest.get(option[0], (0, math.inf))[1]:
                cheapest[option[0]] = option
        for dsp0, (lut0, bram0, picks) in states.items():
            for dsp, lut, bram, name in cheapest.values():
                d, l, b = dsp0 + dsp, lut0 + lut, bram0 + bram
                if d <= cfg["chip"]["dsp"] and l <= lut_budget and b <= cfg["chip"]["bram36"] and l < nxt.get(d, (math.inf,))[0]:
                    nxt[d] = (l, b, picks + (name,))
        states = nxt
    return min(((l, d, b, p) for d, (l, b, p) in states.items()), default=None)


rows = []
for label, use in (("DSP only", ()), ("DSP + generic LUT MACs", ("generic",)), ("DSP + fixed-weight LUT layers", ("const",)),
                   ("DSP + both", ("generic", "const"))):
    lo, hi = 20, 2000  # binary search on the interval (cycles per image)
    while lo < hi:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if best(mid, use) else (mid + 1, hi)
    lut, dsp, bram, picks = best(lo, use)
    rows.append({"scenario": label, "interval": lo, "images_per_s": round(cfg["clock_mhz"] * 1e6 / lo), "dsp": dsp,
                 "lut": round(lut), "bram36": bram, **dict(zip(["Conv1", "Conv2", "Conv3", "FC"], picks))})
table = pd.DataFrame(rows)
table.to_csv(out / "split.csv", index=False)
print(table.T.to_string())
