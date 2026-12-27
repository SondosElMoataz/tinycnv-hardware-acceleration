#!/usr/bin/env python3
"""Analytical audit of the Milestone 2 exploration (two minutes, then seconds from a cache in build/). Writes results/timeloop/m2_audit/analysis.md.

The first screen kept only winners. This script keeps the raw space (wider than the first screen: 1-2 columns, up to 144
lanes per PE, a 4,096-bit port) and answers: where the speedup over the 8x8 design comes from, which parameters
matter, how close the designs are to a mapping-independent bound, what the budgets cost, and how stable the ranking is.
Needs numpy. All resources are estimates of fpga_model.py; `cascade` replaces its DSP PE as described in `cascade_lut`."""

import functools
import itertools
import math
import multiprocessing
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "timeloop/scripts"))
import fpga_model as fm

OUT = Path(__file__).resolve().parents[1]
DF, MULT, DRAIN = ["os", "ws", "is", "rs"], ["lut", "dsp2", "dsp4"], ["row", "row2", "row4"]
ROWS, COLS = [1, 2, 4, 6, 8, 12, 16, 20, 24, 32, 48, 64], [1, 2, 4, 6, 8, 12, 16, 24, 32, 48, 64]
LANES = [1, 2, 3, 4, 6, 8, 9, 12, 16, 18, 24, 27, 32, 36, 48, 72, 96, 144]
FIELDS = ["df", "mult", "rows", "cols", "lanes", "crs", "nibble", "slots", "wbits", "drain", "pow2", *fm.LAYERS, "cycles",
          "energy", "lut_pe", "lut", "ff", "bram", "dsp", "banks"]
RTL_8X8 = {"rows": 8, "cols": 8, "lanes": 1, "lane_mode": "c", "slots": 8, "wbits": 32, "drain": "one", "overlap": False,
           "conv1": "wide", "mult": "lut"}
FINALIST = {"rows": 32, "cols": 8, "lanes": 9, "lane_mode": "crs", "slots": 4, "wbits": 2048, "drain": "row2", "overlap": True,
            "conv1": "nibble", "mult": "dsp4"}


def evaluate_group(base):
    df, mult, rows, cols, lanes, mode, conv1 = base
    cfg = {"dataflow": df, "mult": mult, "rows": rows, "cols": cols, "lanes": lanes, "lane_mode": mode, "conv1": conv1,
           "overlap": True, "wstore": "bram", "fbw": 1}
    if (df == "rs" and rows < 3) or not fm.valid_primary(cfg):
        return []
    out = []
    for s, w, d in itertools.product([1, 2, 4, 8] if df == "os" else [1], [256, 512, 1024, 2048, 4096], DRAIN):
        c = {**cfg, "slots": s, "wbits": w, "drain": d, "banks": "exact"}
        r = fm.evaluate(c)
        for banks in ("exact", "pow2"):
            q = fm.resources({**c, "banks": banks}, r["perfs"])
            if q["lut"] <= 1.6 * fm.DEVICE["lut"] and all(q[k] <= fm.DEVICE[k] for k in ("ff", "bram36", "dsp")):
                out.append((DF.index(df), MULT.index(mult), rows, cols, lanes, mode == "crs", conv1 == "nibble", s, w, DRAIN.index(d),
                            banks == "pow2", *(p["cycles"] for p in r["perfs"].values()), r["cycles"], r["energy"],
                            q["lut_pe_total"], q["lut"], q["ff"], q["bram36"], q["dsp"], q["feature_banks"]))
    return np.array(out, np.float32) if out else []


def cascade_lut(x):
    """LUTs when packed DSPs sum their products in the DSP cascade and unpack once per nine lanes.

    A field is 11 bits; nine W4 x A4 products reach 9 x 7 x 15 = 945 < 1,024, ten do not fit. Per PE: 11 LUTs of field
    correction per cascade, 13-bit adders joining cascades, the accumulator, its slots and 10 LUTs of input skew
    (an assumption). Nothing here has been synthesised."""
    groups = np.ceil(x["lanes"] / 9)
    pe = groups * 11 + (groups - 1) * 13 + 18 + np.where(x["slots"] > 1, 18 * np.ceil(x["slots"] / 4), 0) + 4 + 10
    return x["lut"] - x["lut_pe"] + pe * x["rows"] * x["cols"]


def speedup_shares():
    """Shapley shares: the average speedup of a change over every order of applying the changes."""
    groups = {"Array 8 x 8 to 32 x 8": ["rows", "cols"], "Multipliers per PE 1 to 9": ["lanes", "lane_mode"], "Weight port 32 to 2,048 bits": ["wbits"],
              "Drain 1 to 64 outputs per cycle": ["drain"], "Drain overlapped with compute": ["overlap"], "Partial-sum slots 8 to 4": ["slots"],
              "Conv1 as two 4-bit passes": ["conv1"], "DSP packing (cycles only)": ["mult"]}
    names, cache = list(groups), {}

    def cycles(chosen):
        if chosen not in cache:
            cfg = dict(RTL_8X8)
            for g in chosen:
                cfg |= {k: FINALIST[k] for k in groups[g]}
            cache[chosen] = fm.evaluate({**fm.DEFAULTS, **cfg})["cycles"]
        return cache[chosen]

    everything, n, rows = frozenset(names), len(names), []
    for g in names:
        rest, share = [x for x in names if x != g], 0
        for k in range(n):
            weight = math.factorial(k) * math.factorial(n - k - 1) / math.factorial(n)
            share += sum(weight * math.log(cycles(frozenset(s)) / cycles(frozenset(s) | {g})) for s in itertools.combinations(rest, k))
        rows.append((g, cycles(frozenset()) / cycles(frozenset([g])), cycles(everything - {g}) / cycles(everything), math.exp(share)))
    return cycles(frozenset()), cycles(everything), rows


def time_losses(cfg):
    """Cycles per layer split into useful work and losses."""
    cfg = {**fm.DEFAULTS, **cfg}
    r, rows = fm.evaluate(cfg), []
    n = r["mac_lanes"]
    for layer, p in r["perfs"].items():
        ideal, ops = fm.macs(layer) / n, fm.operations(cfg, layer) / n
        overhead = p["tiles"] * (fm.TILE_OVERHEAD + p["fill"])
        bits = p["weight_fetch"] * fm.WEIGHT_BITS + p["input_fetch"] * p["in_bits"]
        rows.append([layer, p["cycles"], ideal, ops - ideal, p["compute_cycles"] - ops, overhead,
                     p["cycles"] - p["compute_cycles"] - overhead, ideal / p["cycles"], ops / p["cycles"],
                     8 * fm.macs(layer) / bits, p["bound"]])
    return r["cycles"], rows


@functools.cache
def fewest_cycles(dims, left):
    """Smallest product of the remaining loop lengths when `left` multipliers can still be spread over `dims`."""
    return min(q * fewest_cycles(dims[1:], left // f) for f, q in dims[0] if f <= left) if dims else 1


def mapping_bound(n):
    """Fewest compute cycles of any static integer unrolling with n multipliers, whatever the dataflow or array shape."""
    total = []
    for name, l in fm.LAYERS.items():
        kernel = [(1, 9), (2, 6), (3, 3), (4, 4), (6, 2), (9, 1)] if l["R"] == 3 else [(1, 1)]
        dims = [kernel, *(sorted({math.ceil(l[d] / q): q for q in {math.ceil(l[d] / f) for f in range(1, l[d] + 1)}}.items()) for d in "MCPQ")]
        dims.append([(1, 2), (2, 1)] if name == "conv1" else [(1, 1)])

        dims.sort(key=len)

        total.append(fewest_cycles(tuple(map(tuple, dims)), n))
    return total


def variance(x, mask, y, params):
    """Share of the variance of y explained by each parameter and by the largest pairwise interactions."""
    codes = [np.unique(x[p][mask], return_inverse=True)[1] for p in params]
    y = y[mask]

    def group_mean(js):
        key = np.zeros(len(y), int)
        for j in js:
            key = key * (codes[j].max() + 1) + codes[j]
        return (np.bincount(key, y) / np.maximum(np.bincount(key), 1))[key] - y.mean()

    single = [group_mean([j]) for j in range(len(params))]
    pairs = {f"{params[a]} x {params[b]}": (group_mean([a, b]) - single[a] - single[b]).var() / y.var()
             for a, b in itertools.combinations(range(len(params)), 2)}
    return {p: f.var() / y.var() for p, f in zip(params, single, strict=True)}, sorted(pairs.items(), key=lambda t: -t[1])[:3]


def table(header, rows):
    text = lambda v: f"{v:,.2f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v)
    return ["| " + " | ".join(map(str, header)) + " |", "| " + " | ".join("---" for _ in header) + " |",
            *("| " + " | ".join(text(v) for v in r) + " |" for r in rows), ""]


def main():
    bases = [b for b in itertools.product(DF, MULT, ROWS, COLS, LANES, ["c", "crs"], ["wide", "nibble"])
             if 32 <= b[2] * b[3] * b[4] <= 12288 and not (b[6] == "wide" and b[1] != "lut")]
    cache = OUT.parents[2] / f"build/m2_space_v{fm.MODEL_VERSION}.npy"  # delete it after changing the grid above
    if not cache.exists():
        cache.parent.mkdir(exist_ok=True)
        with multiprocessing.Pool() as pool:
            np.save(cache, np.concatenate([r for r in pool.imap(evaluate_group, bases, chunksize=16) if len(r)]))
        print("cached", cache, flush=True)
    data = np.load(cache)
    x = {f: data[:, i] for i, f in enumerate(FIELDS)}
    pct = {"lut": 100 * x["lut"] / fm.DEVICE["lut"], "ff": 100 * x["ff"] / fm.DEVICE["ff"], "bram": 100 * x["bram"] / fm.DEVICE["bram36"],
           "dsp": 100 * x["dsp"] / fm.DEVICE["dsp"]}
    size, area = x["rows"] * x["cols"] * x["lanes"], np.maximum.reduce(list(pct.values()))
    casc = 100 * cascade_lut(x) / fm.DEVICE["lut"]
    packed = (x["df"] == 0) & (x["mult"] == 2)

    def best(mask, key=None):
        k = np.flatnonzero(mask)
        return k[np.lexsort((area[k], (x["cycles"] if key is None else key)[k]))[0]] if len(k) else None

    def name(i):
        return f"{DF[int(x['df'][i])]} {int(x['rows'][i])}x{int(x['cols'][i])}x{int(x['lanes'][i])} {MULT[int(x['mult'][i])]}"

    def cell(i):
        return "none" if i is None else f"{int(x['cycles'][i]):,}"

    out = ["# Analytical audit of the Milestone 2 exploration", "",
           ("Generated by `side_checks/audit.py`; interpretation in [MILESTONE_2_AUDIT.md](../../../docs/MILESTONE_2_AUDIT.md). "
            f"{len(data):,} configurations. Model estimates, not measurements."), ""]
    start, end, shares = speedup_shares()
    out += [f"## Speedup from the 8 x 8 RTL ({start:,} cycles) to `os32x8l9crs` ({end:,} cycles)", "",
            *table(["Change", "Speedup alone", "Speedup when added last", "Average share (Shapley)"], shares),
            f"The shares multiply to {start / end:.1f}x.", ""]
    for title, cfg in (("8 x 8 RTL", RTL_8X8), ("`os32x8l9crs`", FINALIST)):
        cycles, rows = time_losses(cfg)
        out += [f"## Time per layer, {title} ({cycles:,} cycles)", "",
                *table(["Layer", "Cycles", "Ideal", "Second 4-bit pass", "Idle multipliers", "Tile overhead", "Stalls and drain", "MAC utilization",
                        "Issued-operation utilization", "MACs per byte read", "Bound"], rows)]
    out += ["## Bound for any mapping or dataflow", "",
            *table(["Multipliers", *fm.LAYERS, "Total", "Total with a 2,048-bit weight port"],
                   [[n, *(b := mapping_bound(n)), sum(b), sum(b) - b[3] + max(b[3], 128)] for n in (64, 576, 1152, 2304, 4608)])]
    params = ["rows", "cols", "lanes", "crs", "nibble", "slots", "wbits", "drain"]
    core = (np.isin(x["rows"], [8, 16, 32, 64]) & np.isin(x["cols"], [4, 8, 16, 32]) & np.isin(x["lanes"], [2, 4, 8, 9, 16]) & (x["mult"] == 0)
            & (x["pow2"] == 0) & (size <= 4608) & (size >= 256))
    rows = []
    for k, df in enumerate(DF):
        for label, y in (("cycles", np.log2(x["cycles"])), ("cycles x multipliers", np.log2(x["cycles"] * size))):
            single, pairs = variance(x, core & (x["df"] == k), y, params if df == "os" else [p for p in params if p != "slots"])
            rows.append([df, label, *(f"{100 * single.get(p, 0):.0f}%" for p in params), "; ".join(f"{p} {100 * v:.0f}%" for p, v in pairs)])
    out += ["## Which parameters explain the variation", "", *table(["Dataflow", "Quantity (log)", *params, "Largest interactions"], rows)]
    budgets = (5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 70, 80)
    out += ["## Fewest cycles when every resource stays within one budget", "",
            *table(["Budget %", *DF, "Fastest design"], [[b, *(cell(best((area <= b) & (x["df"] == k))) for k in range(4)), name(best(area <= b))] for b in budgets]),
            "LUT multipliers only (FF within the larger of the budget and 35%, port up to 2,048 bits):", "",
            *table(["LUT budget %", *DF], [[b, *(cell(best((x["mult"] == 0) & (x["df"] == k) & (pct["lut"] <= b) & (pct["ff"] <= max(b, 35)) & (x["wbits"] <= 2048)))
                                                 for k in range(4))] for b in (12, 20, 35, 50, 70)])]
    common = (pct["ff"] <= 35) & (pct["bram"] <= 25)
    rows = []
    for d in (12, 25, 37, 50, 75):
        i, j = best(common & (pct["lut"] <= 35) & (pct["dsp"] <= d)), best(common & packed & (casc <= 35) & (pct["dsp"] <= d))
        rows.append([d, name(i), int(x["cycles"][i]), f"{pct['lut'][i]:.0f}", name(j), int(x["cycles"][j]), f"{casc[j]:.0f}"])
    f = np.flatnonzero(packed & (x["rows"] == 32) & (x["cols"] == 8) & (x["lanes"] == 9) & (x["crs"] == 1) & (x["slots"] == 4)
                       & (x["wbits"] == 2048) & (x["drain"] == 1) & (x["pow2"] == 0))[0]
    out += ["## DSP limit and DSP cascade, LUT within 35%", "",
            *table(["DSP limit %", "Current PE", "Cycles", "LUT %", "Cascade PE", "Cycles", "LUT %"], rows),
            f"`os32x8l9crs`: {pct['lut'][f]:.1f}% LUT now, {casc[f]:.1f}% with the cascade.", ""]
    out += dsp_budgets(x, pct, casc)
    targets = common & (pct["dsp"] <= 25) & (x["wbits"] <= 2048)
    out += ["## Shapes with the same number of multipliers (OS, packed DSPs, port up to 2,048 bits)", ""]
    for n in (1152, 2304, 4608):
        found = []
        for r, c_, l in itertools.product(ROWS, COLS, LANES):
            if r * c_ * l == n and (i := best(packed & (x["rows"] == r) & (x["cols"] == c_) & (x["lanes"] == l) & (x["wbits"] <= 2048) & (x["drain"] <= 1))) is not None:
                found.append([int(x["cycles"][i]), f"{r}x{c_}x{l}", f"{pct['lut'][i]:.0f}", int(x["banks"][i]), f"{x['energy'][i] / 1e6:.2f} M"])
        found.sort(key=lambda v: v[0])
        out += [f"{n:,} multipliers: {len(found)} shapes, best 8 and worst", "", *table(["Cycles", "Shape", "LUT %", "Feature banks", "Energy"], [*found[:8], found[-1]])]
    out += ["## Weight port (OS, best design for each multiplier count)", "",
            *table(["Multipliers", 256, 512, 1024, 2048, 4096], [[n, *(cell(best((size == n) & (x["df"] == 0) & (x["wbits"] == w) & (x["nibble"] == 1)))
                                                                       for w in (256, 512, 1024, 2048, 4096))] for n in (576, 1152, 2304, 4608)]),
            "## If the LUTs of OS designs are underestimated (35% LUT, 25% DSP)", "",
            *table(["OS LUT factor", *DF], [[float(k), *(cell(best(targets & (x["df"] == d) & (pct["lut"] * (k if d == 0 else 1) <= 35))) for d in range(4))]
                                            for k in (1, 1.25, 1.5, 1.75, 2, 2.5)])]
    out += monte_carlo(x, pct, targets)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "analysis.md").write_text("\n".join(out) + "\n")
    print("wrote", OUT / "analysis.md")


def dsp_budgets(x, pct, casc):
    """Fastest OS design per DSP budget, for both PE structures and two assumptions about the pipeline latency."""
    base = (x["df"] == 0) & (x["mult"] == 2) & (x["nibble"] == 1) & (x["wbits"] <= 2048) & (pct["ff"] <= 35) & (pct["bram"] <= 25)

    def config(i):
        return {**fm.DEFAULTS, **FINALIST, "rows": int(x["rows"][i]), "cols": int(x["cols"][i]), "lanes": int(x["lanes"][i]),
                "lane_mode": "crs" if x["crs"][i] else "c", "slots": int(x["slots"][i]), "wbits": int(x["wbits"][i]),
                "drain": DRAIN[int(x["drain"][i])], "banks": "pow2" if x["pow2"][i] else "exact"}

    def exposed(i):
        """Cycles when every tile waits for the 15-cycle pipeline; the default charges fm.TILE_OVERHEAD."""
        perfs = fm.evaluate(config(i))["perfs"].values()
        return int(x["cycles"][i]) + (15 - fm.TILE_OVERHEAD) * sum(p["tiles"] for p in perfs)

    out = ["## DSP budget", "",
           (f"OS, packed DSPs, FF within 35%, BRAM within 25%, weight port up to 2,048 bits. `Exposed` charges a 15-cycle pipeline to every tile instead of "
            f"{fm.TILE_OVERHEAD} cycles, and picks its own fastest design. Elasticity: % fewer cycles per % more DSPs used, against the row above."), ""]
    for limit in (35, 50):
        for label, lut in (("DSP cascade", casc), ("unpacked per product", pct["lut"])):
            rows, last = [], None
            for budget in (12.5, 25, 37.5, 50, 62.5, 75, 87.5, 100):
                k = np.flatnonzero(base & (lut <= limit) & (pct["dsp"] <= budget))
                i = k[np.lexsort((lut[k], x["cycles"][k]))[0]]
                near = k[np.argsort(x["cycles"][k])[:400]]
                slow, j = min((exposed(j), j) for j in near)
                cycles, dsp = float(x["cycles"][i]), float(pct["dsp"][i])
                grew = last is not None and dsp > last[1] + 0.5
                shape = lambda i: "x".join(str(int(x[f][i])) for f in ("rows", "cols", "lanes"))
                rows.append([budget, shape(i), int(cycles), f"{100 * (1 - cycles / last[0]):.0f}%" if last else "",
                             f"{math.log(last[0] / cycles) / math.log(dsp / last[1]):.2f}" if grew else "",
                             f"{100 * fm.TOTAL_MACS / cycles / float(x['rows'][i] * x['cols'][i] * x['lanes'][i]):.0f}", f"{dsp:.1f}", f"{lut[i]:.1f}",
                             f"{pct['ff'][i]:.1f}", f"{pct['bram'][i]:.1f}", int(x["banks"][i]), shape(j), slow])
                last = cycles, dsp
            out += [f"### {label}, LUT within {limit}%", "",
                    *table(["DSP budget %", "Fastest", "Cycles", "Fewer cycles", "Elasticity", "MAC utilization %", "DSP %", "LUT %", "FF %", "BRAM %",
                            "Feature banks", "Fastest, exposed", "Cycles, exposed"], rows)]
    return out


def monte_carlo(x, pct, targets, draws=300):
    """Random errors in every cost group and a clock penalty for fan-out and banking; the ranges are assumptions."""
    rng = np.random.default_rng(1)
    keep = np.flatnonzero(targets & (pct["lut"] <= 90) & (x["drain"] <= 1))
    df, mult = x["df"][keep].astype(int), x["mult"][keep].astype(int)
    pe, other = (100 * v[keep] / fm.DEVICE["lut"] for v in (x["lut_pe"], x["lut"] - x["lut_pe"]))
    fan, banks = np.maximum(np.log2(np.maximum(x["rows"], x["cols"])[keep] / 8), 0), np.maximum(np.log2(np.maximum(x["banks"][keep], 2)) - 3, 0)
    shapes = np.stack([x[k][keep] for k in ("rows", "cols", "lanes")], 1).astype(int)
    wins, flows = {}, {}
    for _ in range(draws):
        spread = lambda lo, hi, n: math.exp(rng.uniform(math.log(lo), math.log(hi))) * np.exp(rng.normal(0, 0.2, n))
        lut = pe * spread(0.7, 2, 4)[df] * np.exp(rng.normal(0, 0.2, 3))[mult] + other * spread(0.7, 2.5, 4)[df]
        time = x["cycles"][keep] * (1 + rng.uniform(0, 0.12) * fan + rng.uniform(0, 0.12) * banks)
        i = np.where(lut <= 35, time, np.inf).argmin()
        label = f"{DF[df[i]]} {'x'.join(map(str, shapes[i]))} {MULT[mult[i]]}"
        wins[label] = wins.get(label, 0) + 1
        flows[DF[df[i]]] = flows.get(DF[df[i]], 0) + 1
    top = sorted(wins.items(), key=lambda t: -t[1])[:8]
    return ["## Ranking under random cost and clock errors", "",
            (f"{draws} draws. PE LUTs x0.7-2 and other LUTs x0.7-2.5, each with 20% extra spread per dataflow; up to 12% slower clock per doubling of "
            "fan-out above 8 and of feature banks above 8. The ranges are assumptions."), "",
            "Winning dataflow: " + ", ".join(f"{k} {100 * v / draws:.0f}%" for k, v in sorted(flows.items(), key=lambda t: -t[1])) + ".", "",
            *table(["Winning design", "Share of draws"], [[k, f"{100 * v / draws:.0f}%"] for k, v in top])]


if __name__ == "__main__":
    main()
