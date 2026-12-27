#!/usr/bin/env python3
"""Summarise the FPGA design-space exploration: Timeloop runs, analytical screening and Pareto analysis.

Reads results/timeloop/m2/{configs.json,runs.csv,searches/,screening/}; partial sweeps are allowed. Writes summary.md, layers.csv, network.csv and, with --plots, plots/*.png.

Timeloop cycles assume double buffering at every level. Two hardware effects that Timeloop v3 does not
capture are applied here, from the run's own mapping:
  * drain: finished outputs leave through `drain_units` threshold/pool units; each output tile (active
    PEs x PsumRF tile, or the AccBuf tile for the other dataflows) needs tile/drain_units cycles, overlapped with the next tile, plus TILE_OVERHEAD;
  * halo sharing: v3 multicasts only identical data, so for window lanes (S/R across lanes) the
    FeatureBuf input reads are scaled to the distinct pixels the banks actually deliver.
Energy is recomputed from Timeloop's access counts with the coefficients of fpga_model.py (relative
units, dynamic only). Resources are the analytical estimates of fpga_model.py, not measurements.
"""

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fpga_arch
import fpga_model as fm

LAYER_OF = {"conv1": "conv1", "conv1_rgb8": "conv1", "conv2": "conv2", "conv3": "conv3",
            "fc1_m2d": "fc1", "fc2_m2d": "fc2", "fc1": "fc1", "fc2": "fc2"}
ORDER = ["conv1", "conv2", "conv3", "fc1", "fc2"]


def level_blocks(text):
    body = text.split("\nNetworks\n", 1)[0]
    return {m.group(1): block for m, block in
            ((re.search(r"=== (\w+) ===", b), b) for b in body.split("\nLevel ")[1:]) if m}


def ds_value(block, ds, label):
    part = block.split(f"    {ds}:\n", 1)
    if len(part) < 2:
        return 0.0
    sub = re.split(r"\n    \w+:\n", part[1], maxsplit=1)[0]  # this data space only
    m = re.search(rf"{re.escape(label)}\s*:\s*([-\d.e+]+)", sub)
    return float(m.group(1)) if m else 0.0


def parse_run(path):
    text = path.read_text()
    blocks = level_blocks(text)
    get = lambda lvl, ds, lab: ds_value(blocks.get(lvl, ""), ds, lab)
    acc = lambda lvl, ds: sum(get(lvl, ds, f"Scalar {k} (per-instance)") * get(lvl, ds, "Utilized instances (max)")
                              for k in ("reads", "updates", "fills"))
    return {
        "cycles": int(re.search(r"\nCycles: (\d+)", text).group(1)),
        "computes": int(re.search(r"Computes \(total\)\s*:\s*(\d+)", text).group(1)),
        "tl_energy": float(re.search(r"\nEnergy: ([\d.]+) uJ", text).group(1)) * 1e6,
        "w_reads": get("WeightStore", "Weights", "Scalar reads (per-instance)"),
        "i_reads": get("FeatureBuf", "Inputs", "Scalar reads (per-instance)"),
        "psum_tile": get("PsumRF", "Outputs", "Utilized capacity"),
        "acc_tile": get("AccBuf", "Outputs", "Utilized capacity"),
        "psum_pes": get("PsumRF", "Outputs", "Utilized instances (max)"),
        "psum_acc": acc("PsumRF", "Outputs"),
        "acc_acc": acc("AccBuf", "Outputs"),
        "wreg_acc": acc("WeightReg", "Weights"),
        "ireg_acc": acc("InputReg", "Inputs"),
    }


def layer_result(cfg, layer, run):
    perf = fm.layer_perf(cfg, layer)
    in_bits = perf["in_bits"]
    real = fm.macs(layer) * (2 if layer == "conv1" and cfg["conv1"] == "nibble" else 1)
    chain = cfg["dataflow"] != "os"  # partial sums travel along a PE chain into AccBuf
    reg_depth = 3 if cfg["dataflow"] == "rs" else 1
    drain_units = fm.drain_units(cfg)
    tile_outputs = run["acc_tile"] if chain else run["psum_tile"] * run["psum_pes"]
    tiles = math.ceil(fm.outputs(layer) / tile_outputs)
    t_drain = math.ceil(tile_outputs / drain_units)
    busy = max(run["cycles"], tiles * t_drain) if cfg["overlap"] else run["cycles"] + tiles * t_drain
    if chain and cfg["fbw"] != 1:
        busy = max(busy, math.ceil(perf["compute_cycles"] * perf["delivered"] / fm.feature_words(cfg)))
    cycles = busy + tiles * fm.TILE_OVERHEAD + (t_drain if cfg["overlap"] else 0)
    # Count distinct pixels only. Timeloop shares pixels between PEs for some placements and not for others;
    # the nearer of the two expected counts tells which happened.
    expected = perf["input_fetch"] / perf["halo"]
    shared = abs(run["i_reads"] - expected) <= abs(run["i_reads"] - expected * perf["unshared"])
    i_reads = run["i_reads"] * perf["halo"] / (1 if shared else perf["unshared"])
    mac_bits = 8 if cfg["conv1"] == "wide" else 4
    lanes = cfg["lanes"]
    feat_e = 1 / 16 * 6 * math.sqrt(2 * fm.FEATURE_PAGE_BITS / 8 / fm.SRAM_REF_BYTES)  # per bit
    psum_e = fm.storage_energy(18, 1, cfg["slots"] * 18 / 8, fm.RF_REF_BYTES)
    acc_e = fm.storage_energy(18, 6, math.prod(fm.accumulator(cfg)) * 18 / 8, fm.SRAM_REF_BYTES) if chain else 0
    chain_hops = real / lanes / (perf["hold"] if cfg["dataflow"] == "rs" else 1) if chain else 0
    energy = {
        "mac": real * (fm.e_mult(mac_bits) + (1 - 1 / lanes) * fm.e_add(mac_bits + 6) + fm.e_add(18) / lanes),
        "rf": run["psum_acc"] * psum_e + run["wreg_acc"] * fm.storage_energy(4, 1, reg_depth * 0.5, fm.RF_REF_BYTES)
              + run["ireg_acc"] * fm.storage_energy(in_bits, 1, reg_depth * in_bits / 8, fm.RF_REF_BYTES)
              + run["acc_acc"] * acc_e
              + chain_hops * 18 * fm.E_BIT_HOP,  # one hop per PE along the partial-sum chain
        "weights": run["w_reads"] * fm.WEIGHT_BITS / 16 * 6 * math.sqrt(fm.TOTAL_WEIGHT_BITS / 8 / fm.SRAM_REF_BYTES),
        "features": (i_reads * in_bits + fm.stored_outputs(layer) * 4) * feat_e,
        "network": (run["w_reads"] * fm.WEIGHT_BITS * cfg["cols"] + i_reads * in_bits * cfg["rows"]) * fm.E_BIT_HOP,
        "drain": fm.outputs(layer) * ((0 if chain else psum_e) + (15 * fm.e_add(18) if layer != "fc2" else 0)),
    }
    lanes_total = cfg["rows"] * cfg["cols"] * lanes
    return {
        "cycles": cycles, "tl_cycles": run["cycles"], "analytic_cycles": perf["cycles"],
        "util": fm.macs(layer) / (cycles * lanes_total), "padded_macs": run["computes"], "real_macs": real,
        "energy": sum(energy.values()), "energy_parts": energy, "tl_energy": run["tl_energy"],
        "weight_reuse": fm.macs(layer) / max(run["w_reads"], 1), "input_reuse": fm.macs(layer) / max(i_reads, 1),
        "weight_bits_per_cycle": run["w_reads"] * 4 / cycles, "input_bits_per_cycle": i_reads * in_bits / cycles,
        "w_reads": run["w_reads"], "i_reads": i_reads, "tiles": tiles,
    }


def load(out, configs):
    """Results keyed [config][dataflow tag][layer], and the number of finished and planned runs."""
    results, done, planned = {}, 0, 0
    with (out / "runs.csv").open() as handle:
        for task in csv.DictReader(handle):
            planned += 1
            run_dir = out / task["output"]
            if not (run_dir / "done.json").is_file():
                continue
            done += 1
            layer = LAYER_OF[task["layer"]]
            run = parse_run(run_dir / f"{task['tool']}.stats.txt")
            cfg = configs[task["config"]]["config"]
            shape = fpga_arch.padded_instance(cfg, layer)[0]
            expected = math.prod(shape.values()) * (2 if task["layer"] == "conv1_rgb8" else 1)
            if run["computes"] != expected:
                sys.exit(f"{run_dir}: {run['computes']} MACs, expected {expected}")
            results.setdefault(task["config"], {}).setdefault(task["dataflow"], {})[layer] = layer_result(cfg, layer, run)
    return results, done, planned


def network(name, cfg, layers):
    res = fm.evaluate(cfg)["res"]
    cycles = sum(r["cycles"] for r in layers.values())
    lanes = cfg["rows"] * cfg["cols"] * cfg["lanes"]
    return {"name": name, **cfg, "mac_lanes": lanes, "cycles": cycles,
            "analytic_cycles": sum(r["analytic_cycles"] for r in layers.values()),
            "latency_us": cycles / fm.CLOCK_MHZ, "fps": round(fm.CLOCK_MHZ * 1e6 / cycles),
            "util": fm.TOTAL_MACS / (cycles * lanes), "energy": sum(r["energy"] for r in layers.values()),
            "lut": res["lut"], "ff": res["ff"], "bram36": res["bram36"], "dsp": res["dsp"],
            "dsp_pct": 100 * res["dsp"] / fm.DEVICE["dsp"], "lut_pct_pe_x1.5": fm.lut_pct(res, "pe_x1.5"),
            "conv23_util": min(layers[l]["util"] for l in ("conv2", "conv3")), "fanout": res["fanout"],
            "lut_pct": 100 * res["lut"] / fm.DEVICE["lut"], "ff_pct": 100 * res["ff"] / fm.DEVICE["ff"],
            "bram_pct": 100 * res["bram36"] / fm.DEVICE["bram36"],
            "drain_mux_inputs": res["drain_mux_inputs"], "feature_banks": res["feature_banks"],
            "weight_bram36": res["weight_bram36"]}


def fmt(v, nd=0):
    return f"{v:,.{nd}f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v)


def table(header, rows):
    return "\n".join(["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |",
                      *("| " + " | ".join(r) + " |" for r in rows)])


def meets(n):
    """Hard preferences of the selection rule, with PE LUTs x1.5."""
    return (n["lut_pct_pe_x1.5"] <= fm.LUT_BUDGETS[-1] and fm.preferred(n))


def select(nets):
    """Plan section 6: fastest Pareto point that meets the preferences; within 5% take the simplest."""
    cands = [n for n in nets if n["role"] in ("candidate", "interaction", "dataflow")]
    front = fm.pareto(cands, fm.OBJECTIVES)
    pool = [n for n in front if meets(n)]
    if not pool:
        return None, None
    best = min(n["cycles"] for n in pool)
    pick = min((n for n in pool if n["cycles"] <= 1.05 * best),
               key=lambda n: (n["feature_banks"], n["wbits"], n["energy"]))
    return pick, min(front, key=lambda n: n["cycles"])


def sum_layers(result, layers, key):
    return sum(result[l][key] for l in layers) if all(l in result for l in layers) else None


def change(new, old):
    return "-" if new is None or not old else f"{new / old - 1:+.1%}"


def markdown(nets, results, configs, counts, done, planned):
    ordered = sorted(nets, key=lambda n: n["cycles"])
    own = lambda n: results[n["name"]][n["dataflow"]]
    convs = ("conv1", "conv2", "conv3")
    pick, fastest = select(nets)
    out = ["# TinyCNV FPGA architecture exploration (XCZU9EG)", "",
           ("Generated by `timeloop/scripts/summarize_dse.py`. Cycles: Timeloop v3.0.3 with pinned spatial factors, "
           "plus the drain bound (see script docstring). Latency at 100 MHz. Energy: relative dynamic units "
           "(1 = one 16-bit read of a 0.5 KB RF), not FPGA power. LUT/FF/BRAM/DSP: analytical estimates "
           "(`fpga_model.py`), not Vivado results. Device capacities: DS891 v1.11.1."), "",
           f"**{done} of {planned} planned runs are finished.**" + ("" if done == planned else
           " Tables below are incomplete and the selection is provisional."), "",
           "## Screening", "",
           (f"{counts['total']:,} configurations evaluated; {counts['over_capacity']:,} exceed a device capacity and "
           f"{counts['over_preference']:,} more miss a preference (FF, BRAM, DSP or Conv2/Conv3 utilization). "
           f"The nominal (cycles, LUT, DSP, energy) front has {counts['pareto']:,} points."), ""]
    if pick:
        out += ["## Selection", "",
                f"The rule in [MILESTONE_2_PLAN.md](../../../docs/MILESTONE_2_PLAN.md) selects `{pick['name']}`: "
                f"{pick['cycles']:,} cycles, {pick['lut_pct']:.1f}% LUT ({pick['lut_pct_pe_x1.5']:.1f}% with PE LUTs "
                f"x1.5), {pick['dsp_pct']:.1f}% DSP, {pick['bram_pct']:.1f}% BRAM."
                + (f" The fastest Pareto point overall is `{fastest['name']}` ({fastest['cycles']:,} cycles), which "
                   f"{'also meets' if meets(fastest) else 'misses'} the preferences." if fastest is not pick else ""), ""]
    out += ["## Network level (E1 and complete E2 configurations)", "",
            table(["Configuration", "Dataflow", "Array", "Lanes", "Multiplier", "Slots", "W port", "Banks", "Cycles",
                   "vs model", "Latency us", "Util.", "Energy", "LUT %", "LUT % (PE x1.5)", "FF %", "BRAM %", "DSP %"],
                  [[n["name"], n["dataflow"], f"{n['rows']}x{n['cols']}", f"{n['lanes']} {n['lane_mode']}", n["mult"],
                    fmt(n["slots"]), fmt(n["wbits"]), fmt(n["feature_banks"]), fmt(n["cycles"]),
                    change(n["cycles"], n["analytic_cycles"]), fmt(n["latency_us"], 1), fmt(n["util"], 2),
                    fmt(n["energy"] / 1e6, 2) + " M", *(fmt(float(n[k]), 1) for k in
                    ("lut_pct", "lut_pct_pe_x1.5", "ff_pct", "bram_pct", "dsp_pct"))] for n in ordered]), "",
            "## Per-layer cycles and utilization", "",
            table(["Configuration", *[f"{l} cycles" for l in ORDER], *[f"{l} util." for l in ORDER]],
                  [[n["name"], *[fmt(own(n)[l]["cycles"]) for l in ORDER],
                    *[fmt(own(n)[l]["util"], 2) for l in ORDER]] for n in ordered]), "",
            "## Data movement (network totals)", "",
            table(["Configuration", "Weight reads (codes)", "Input reads (words)", "Weight reuse", "Input reuse",
                   "Peak weight b/cycle", "Peak input b/cycle", "MAC", "RF/AccBuf", "Weights", "Features", "Network",
                   "Drain"],
                  [[n["name"], fmt(int(sum_layers(own(n), ORDER, "w_reads"))),
                    fmt(int(sum_layers(own(n), ORDER, "i_reads"))),
                    fmt(fm.TOTAL_MACS / sum_layers(own(n), ORDER, "w_reads"), 1),
                    fmt(fm.TOTAL_MACS / sum_layers(own(n), ORDER, "i_reads"), 1),
                    fmt(max(own(n)[l]["weight_bits_per_cycle"] for l in ORDER), 0),
                    fmt(max(own(n)[l]["input_bits_per_cycle"] for l in ORDER), 0),
                    *[f"{sum(own(n)[l]['energy_parts'][k] for l in ORDER) / n['energy']:.0%}"
                      for k in ("mac", "rf", "weights", "features", "network", "drain")]] for n in ordered]), ""]
    flows_ = fm.SPACE["dataflow"]
    ranked = {}
    for n in ordered:
        if n["role"] == "candidate":
            ranked.setdefault(n["dataflow"], []).append(n)
    rows = []
    for df, group in ranked.items():
        fast, low = group[0], min(group, key=lambda n: n["energy"])
        rows.append([df, fast["name"], fmt(fast["cycles"]), fmt(fast["energy"] / 1e6, 2) + " M",
                     *(fmt(float(fast[k]), 1) for k in ("lut_pct", "dsp_pct", "bram_pct")),
                     low["name"], fmt(low["cycles"]), fmt(low["energy"] / 1e6, 2) + " M"])
    out += ["## Best candidate of each dataflow (E1)", "",
            table(["Dataflow", "Fastest", "Cycles", "Energy", "LUT %", "DSP %", "BRAM %", "Lowest energy", "Cycles",
                   "Energy"], rows), ""]
    rows, mixes = [], []
    for base in dict.fromkeys(info["base"] for info in configs.values() if info["role"] == "dataflow"):
        names = {configs[base]["config"]["dataflow"]: base}
        names |= {info["config"]["dataflow"]: name for name, info in configs.items()
                  if info["role"] == "dataflow" and info["base"] == base}
        runs = {df: results.get(names[df], {}).get(df, {}) for df in flows_}
        for l in ORDER:
            have = {df: r[l] for df, r in runs.items() if l in r}
            rows.append([base, l, *(f"{have[df]['cycles']:,} / {have[df]['energy'] / fm.macs(l):.2f}" if df in have else "-"
                                    for df in flows_),
                         min(have, key=lambda df: have[df]["cycles"]) if len(have) == len(flows_) else "-"])
        totals = {df: sum_layers(r, ORDER, "cycles") for df, r in runs.items()}
        if None not in totals.values():
            single = min(totals, key=totals.get)
            mix = sum(min(r[l]["cycles"] for r in runs.values()) for l in ORDER)
            mixes.append([base, *(fmt(totals[df]) for df in flows_), single, fmt(mix), change(mix, totals[single])])
    heads = [df.upper() for df in flows_]
    out += ["## E2: every dataflow on the same array", "",
            ("The best array of each dataflow also runs the other three with the same rows, columns, lanes and ports. "
             "Cells: cycles / energy per MAC."), "",
            table(["Array", "Layer", *heads, "Fewest cycles"], rows), "",
            ("Network cycles, and the bound for hardware that switches dataflow per layer. The extra control, routing "
             "and storage of such hardware are not costed."), "",
            table(["Array", *heads, "Best single", "Per-layer best", "Gain"], mixes), ""]
    layers = (*convs, "fc1")
    rows = []
    for name, info in configs.items():
        if info["role"] != "interaction":
            continue
        df = info["config"]["dataflow"]
        new, old = results.get(name, {}).get(df, {}), results.get(info["base"], {}).get(df, {})
        lut = [fm.evaluate(configs[c]["config"])["res"]["lut"] for c in (name, info["base"])]
        rows.append([info["base"], info["variant"], *(change(new.get(l, {}).get("cycles"), old.get(l, {}).get("cycles"))
                                                      for l in layers),
                     *(change(sum_layers(new, layers, k), sum_layers(old, layers, k)) for k in ("cycles", "energy")),
                     change(*lut)])
    out += ["## E3: slots, weight port and feature bandwidth", "", "Change against the base configuration.", "",
            table(["Base", "Variant", *layers, "All four cycles", "All four energy", "LUT"], rows), ""]
    rows = []
    for name, dfs in results.items():
        if not any(tag.endswith(("_large", "_replay")) for tag in dfs):
            continue
        df = configs[name]["config"]["dataflow"]
        for l in ORDER:
            base, large, replay = (dfs.get(df + t, {}).get(l) for t in ("", "_large", "_replay"))
            rows.append([name, l, fmt(base["tl_cycles"]) if base else "-",
                         *(change(large[k], base[k]) if base and large else "-" for k in ("tl_cycles", "energy")),
                         "-" if not (base and replay) else "exact" if all(
                             base[k] == replay[k] for k in ("tl_cycles", "energy")) else "DIFFERS"])
    out += ["## E4/E5: mapper convergence and replay", "",
            ("E4 repeats the search with 8x the size and patience; E5 re-evaluates the E1 mapping with "
            "`timeloop-model`. Raw Timeloop cycles; energy recomputed from the access counts."), "",
            table(["Configuration", "Layer", "E1 cycles", "E4 cycles", "E4 energy", "E5 replay"], rows)]
    return "\n".join(out) + "\n"


def plots(out, nets, results, front):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, ink2, grid, axis = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
    blue, orange, gray = "#257de0", "#f47230", "#b5b5b5"
    series = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": axis, "axes.labelcolor": ink2, "xtick.color": ink2,
                         "ytick.color": ink2, "axes.grid": True, "grid.color": grid, "grid.linewidth": 0.6,
                         "axes.spines.top": False, "axes.spines.right": False, "text.color": ink})
    out.mkdir(parents=True, exist_ok=True)
    pref = [r for r in front if r["preferred"]]
    own = {n["name"]: results[n["name"]][n["dataflow"]] for n in nets}

    def scatter_front(xkey, xlabel, fname, front_keys, title):
        fig, ax = plt.subplots(figsize=(7.2, 4.6))
        ax.scatter([r[xkey] for r in pref], [r["latency_us"] for r in pref], s=3, color=gray, alpha=0.35,
                   linewidths=0, label="Screened Pareto points within preferences (model)")
        f = fm.pareto(front, front_keys)
        f = sorted(f, key=lambda r: r[xkey])
        ax.plot([r[xkey] for r in f], [r["latency_us"] for r in f], color=blue, lw=2,
                label="Two-objective front (model, all feasible)")
        ax.scatter([n[xkey] for n in nets], [n["latency_us"] for n in nets], s=46, color=orange, zorder=3,
                   edgecolors="white", linewidths=2, label="Shortlist and dataflow variants (Timeloop)")
        for n in nets:
            ax.annotate(n["name"], (n[xkey], n["latency_us"]), xytext=(5, 3), textcoords="offset points",
                        fontsize=7.5, color=ink)
        ax.set_yscale("log")
        ax.set_xscale("log" if xkey == "energy_m" else "linear")
        ax.set_xlabel(xlabel)
        ax.set_ylabel("Latency per image at 100 MHz (us, log)")
        ax.set_title(title, loc="left", fontsize=10, color=ink)
        ax.legend(frameon=False, fontsize=7.5, loc="upper right")
        fig.tight_layout()
        fig.savefig(out / fname, dpi=160)
        plt.close(fig)

    for r in front:
        r["latency_us"] = r["cycles"] / fm.CLOCK_MHZ
        r["energy_m"] = r["energy"] / 1e6
    for n in nets:
        n["energy_m"] = n["energy"] / 1e6
    scatter_front("lut_pct", "Estimated LUTs (% of XCZU9EG)", "resource_performance.png", ("cycles", "lut"),
                  "Resource-performance trade-off")
    scatter_front("energy_m", "Relative dynamic energy per image (M units, log)", "energy_latency.png",
                  ("cycles", "energy"), "Energy-latency trade-off")

    ordered = sorted(nets, key=lambda n: n["cycles"], reverse=True)
    names = [n["name"] for n in ordered]
    util = [[own[n][l]["util"] for l in ORDER] for n in names]
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("blue", ["#f3f8fe", "#9dc8f7", "#338ced", "#1757ac", "#0e3d7e"])
    fig, ax = plt.subplots(figsize=(6.4, 4.6))
    im = ax.imshow(util, cmap=cmap, vmin=0, vmax=1, aspect="auto")
    ax.set_xticks(range(len(ORDER)), ORDER)
    ax.set_yticks(range(len(names)), names)
    ax.grid(False)
    for i, row in enumerate(util):
        for j, v in enumerate(row):
            ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=7.5, color="white" if v > 0.55 else ink)
    cb = fig.colorbar(im, ax=ax, fraction=0.04)
    cb.set_label("MAC-lane utilization (real MACs / lane-cycles)", color=ink2)
    cb.outline.set_visible(False)
    ax.set_title("PE utilization per layer (Timeloop + drain)", loc="left", fontsize=10)
    fig.tight_layout()
    fig.savefig(out / "utilization_heatmap.png", dpi=160)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    left = [0.0] * len(names)
    for j, l in enumerate(ORDER):
        share = [own[n][l]["cycles"] / sum(own[n][k]["cycles"] for k in ORDER) for n in names]
        ax.barh(names, share, left=left, color=series[j], edgecolor="white", linewidth=2, label=l, height=0.7)
        left = [a + b for a, b in zip(left, share)]
    for i, n in enumerate(ordered):
        ax.text(1.01, i, f"{n['cycles']:,} cycles", va="center", fontsize=7.5, color=ink)
    ax.set_xlim(0, 1.22)
    ax.set_xticks([0, 0.25, 0.5, 0.75, 1.0], ["0%", "25%", "50%", "75%", "100%"])
    ax.set_xlabel("Share of network cycles")
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, ncol=5, fontsize=7.5, loc="lower center", bbox_to_anchor=(0.45, 1.0))
    ax.set_title("Per-layer cycle breakdown", loc="left", fontsize=10, pad=22)
    fig.tight_layout()
    fig.savefig(out / "layer_breakdown.png", dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "results/timeloop/m2")
    parser.add_argument("--plots", action="store_true", help="also write plots/*.png (needs matplotlib)")
    args = parser.parse_args()
    configs = json.loads((args.out / "configs.json").read_text())
    counts = json.loads((args.out / "screening/counts.json").read_text())
    results, done, planned = load(args.out, configs)
    nets = []
    for name, info in configs.items():
        layers = results.get(name, {}).get(info["config"]["dataflow"], {})
        if all(l in layers for l in ORDER):
            nets.append({**network(name, info["config"], layers), "role": info["role"]})
    if not nets:
        sys.exit(f"{done} of {planned} runs finished; no configuration has all five layers yet")
    (args.out / "summary.md").write_text(markdown(nets, results, configs, counts, done, planned))
    with (args.out / "network.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(nets[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows({k: (round(v, 4) if isinstance(v, float) else v) for k, v in n.items()} for n in nets)
    with (args.out / "layers.csv").open("w", newline="") as handle:
        fields = ["config", "dataflow", "layer", "cycles", "tl_cycles", "analytic_cycles", "util", "real_macs",
                  "padded_macs", "energy", "tl_energy", "w_reads", "i_reads", "weight_reuse", "input_reuse",
                  "weight_bits_per_cycle", "input_bits_per_cycle", "tiles"]
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for name, dfs in sorted(results.items()):
            for df, layers in sorted(dfs.items()):
                for l in (l for l in ORDER if l in layers):
                    writer.writerow({"config": name, "dataflow": df, "layer": l,
                                     **{k: (round(layers[l][k], 4) if isinstance(layers[l][k], float) else layers[l][k])
                                        for k in fields[3:]}})
    print(f"{done} of {planned} runs summarised in {args.out / 'summary.md'}")
    if args.plots:
        with (args.out / "screening/pareto.csv").open() as handle:
            front = list(csv.DictReader(handle))
        for r in front:
            for k in ("cycles", "lut", "energy", "dsp"):
                r[k] = int(r[k])
            r["lut_pct"] = float(r["lut_pct"])
            r["preferred"] = r["preferred"] == "True"
        try:
            plots(args.out / "plots", nets, results, front)
        except ImportError:
            print("plots skipped: matplotlib is missing; rerun with the project environment (uv run ...)")


if __name__ == "__main__":
    main()
