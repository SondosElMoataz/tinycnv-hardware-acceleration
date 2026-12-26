#!/usr/bin/env python3
"""Summarise the FPGA design-space exploration: Timeloop runs, analytical screening and Pareto analysis.

Reads results/timeloop/m2/{configs.json,runs.csv,searches/,screening/}; partial sweeps are allowed. Writes
summary.md, layers.csv, network.csv and, with --plots, plots/*.png. A result counts only if its recorded input
hash matches the current inputs and model version.

Applied here because Timeloop v3 does not model them, from the run's own mapping:
  * drain: each output tile (active PEs x PsumRF tile, or the AccBuf tile) leaves through `drain_units`
    threshold/pool units, overlapped with the next tile, plus TILE_OVERHEAD and the ws line-buffer fill;
  * pixel sharing: v3 multicasts only identical data, so FeatureBuf reads are scaled to the distinct pixels
    that the banks (and the ws line buffer) deliver;
  * partial-sum chains, line buffers, array wires and result collection, by the rules of fpga_model.py.
Energy combines Timeloop's access counts with those rules. It is a relative proxy for data-movement energy.
Resources are analytical estimates, not measurements.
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
import run_m2

LAYER_OF = {"conv1": "conv1", "conv1_rgb8": "conv1", "conv2": "conv2", "conv3": "conv3",
            "fc1_m2d": "fc1", "fc2_m2d": "fc2", "fc1": "fc1", "fc2": "fc2"}
ORDER = ["conv1", "conv2", "conv3", "fc1", "fc2"]
PARTS = ("mac", "psum", "registers", "weights", "features", "network", "result")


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
    in_bits, df = perf["in_bits"], cfg["dataflow"]
    chain = df != "os"  # partial sums travel along a PE chain into AccBuf
    reg_depth = 3 if df == "rs" else 1
    drain_units = fm.drain_units(cfg)
    tile_outputs = run["acc_tile"] if chain else run["psum_tile"] * run["psum_pes"]
    tiles = math.ceil(fm.outputs(layer) / tile_outputs)
    t_drain = math.ceil(tile_outputs / drain_units)
    busy = max(run["cycles"], tiles * t_drain) if cfg["overlap"] else run["cycles"] + tiles * t_drain
    cycles = busy + tiles * (fm.TILE_OVERHEAD + perf["fill"]) + (t_drain if cfg["overlap"] else 0)
    # Count distinct pixels only. Timeloop shares pixels between PEs for some placements and not for others;
    # the nearer of the two expected counts tells which happened.
    expected = perf["input_fetch"] / perf["halo"]
    shared = abs(run["i_reads"] - expected) <= abs(run["i_reads"] - expected * perf["unshared"])
    i_reads = run["i_reads"] * perf["halo"] / (1 if shared else perf["unshared"])
    psum = fm.psum_energy(cfg, layer, perf)
    supply = fm.supply_energy(cfg, layer, perf, run["w_reads"], i_reads)
    acc_e = 0 if not chain else fm.e_bram(18) if df == "ws" else fm.e_small(18, fm.accumulator(cfg)[1])
    energy = {
        "mac": fm.mac_energy(cfg, layer, perf),
        # ws and is have no PE sum store in Timeloop: their pipeline register is charged by the shared rule.
        "psum": (psum["pe"] if df in ("ws", "is") else run["psum_acc"] * fm.e_small(18, cfg["slots"]))
                + psum["chain"] + run["acc_acc"] * acc_e,
        "registers": run["wreg_acc"] * fm.e_small(4, reg_depth) + run["ireg_acc"] * fm.e_small(in_bits, reg_depth),
        "weights": supply["weights"], "features": supply["inputs"], "network": supply["network"],
        "result": psum["result"],
    }
    lanes_total = cfg["rows"] * cfg["cols"] * cfg["lanes"]
    return {
        "cycles": cycles, "tl_cycles": run["cycles"], "analytic_cycles": perf["cycles"],
        "util": fm.macs(layer) / (cycles * lanes_total), "padded_macs": run["computes"],
        "real_macs": fm.operations(cfg, layer),
        "energy": sum(energy.values()), "energy_parts": energy, "analytic_energy": sum(fm.energy(cfg, layer, perf).values()),
        "weight_reuse": fm.macs(layer) / max(run["w_reads"], 1), "input_reuse": fm.macs(layer) / max(i_reads, 1),
        "weight_bits_per_cycle": run["w_reads"] * 4 / cycles, "input_bits_per_cycle": i_reads * in_bits / cycles,
        "w_reads": run["w_reads"], "i_reads": i_reads, "tiles": tiles,
    }


def load(out, configs):
    """Results keyed [config][layer], and the number of finished and planned runs."""
    results, done, planned, stale = {}, 0, 0, 0
    run_m2.OUT = out
    with (out / "runs.csv").open() as handle:
        for task in csv.DictReader(handle):
            planned += 1
            run_dir = out / task["output"]
            if not (run_dir / "done.json").is_file():
                continue
            if not run_m2.finished(task):
                stale += 1
                continue
            done += 1
            layer = LAYER_OF[task["layer"]]
            run = parse_run(run_dir / "timeloop-mapper.stats.txt")
            cfg = configs[task["config"]]["config"]
            shape = fpga_arch.padded_instance(cfg, layer)[0]
            expected = math.prod(shape.values()) * (2 if task["layer"] == "conv1_rgb8" else 1)
            if run["computes"] != expected:
                sys.exit(f"{run_dir}: {run['computes']} MACs, expected {expected}")
            results.setdefault(task["config"], {})[layer] = layer_result(cfg, layer, run)
    if stale:
        print(f"ignored {stale} results of older inputs or another model version")
    return results, done, planned


def network(name, cfg, layers):
    res = fm.evaluate(cfg)["res"]
    cycles = sum(r["cycles"] for r in layers.values())
    pct = {f"{k}_pct": 100 * res[v] / fm.DEVICE[v] for k, v in (("lut", "lut"), ("ff", "ff"), ("bram", "bram36"), ("dsp", "dsp"))}
    lanes = cfg["rows"] * cfg["cols"] * cfg["lanes"]
    return {"name": name, **cfg, "mac_lanes": lanes, "cycles": cycles,
            "analytic_cycles": sum(r["analytic_cycles"] for r in layers.values()),
            "latency_us": cycles / fm.CLOCK_MHZ, "fps": round(fm.CLOCK_MHZ * 1e6 / cycles),
            "util": fm.TOTAL_MACS / (cycles * lanes), "energy": sum(r["energy"] for r in layers.values()),
            "lut": res["lut"], "ff": res["ff"], "bram36": res["bram36"], "dsp": res["dsp"],
            **pct, "footprint": fm.footprint(pct), "lut_pct_pe_x1.5": fm.lut_pct(res, "pe_x1.5"),
            "cycles_overhead_10": cycles + 8 * sum(r["tiles"] for r in layers.values()),
            "conv23_util": min(layers[l]["util"] for l in ("conv2", "conv3")), "fanout": res["fanout"],
            "drain_mux_inputs": res["drain_mux_inputs"], "feature_banks": res["feature_banks"],
            "weight_bram36": res["weight_bram36"]}


def fmt(v, nd=0):
    return f"{v:,.{nd}f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v)


def table(header, rows):
    return "\n".join(["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |",
                      *("| " + " | ".join(r) + " |" for r in rows)])


TARGETS = {"lut_pct": fm.LUT_BUDGETS[-1], **fm.PREFERENCES}


def misses(n):
    """Design targets that a design does not meet."""
    short = {"lut_pct": "LUT", "ff_pct": "FF", "bram_pct": "BRAM", "dsp_pct": "DSP", "conv23_util": "Conv2/3 util."}
    return ", ".join(name for k, name in short.items() if (n[k] < TARGETS[k] if k == "conv23_util" else n[k] > TARGETS[k]))


def sum_layers(result, layers, key):
    return sum(result[l][key] for l in layers) if all(l in result for l in layers) else None


def change(new, old):
    return "-" if new is None or not old else f"{new / old - 1:+.1%}"


def candidates(nets):
    return [n for n in nets if n["role"] == "candidate"]


def lowest_energy_under_scaling(nets, results):
    """The least-energy design within the targets when one energy class is wrong by a factor of four."""
    pool = [n for n in candidates(nets) if fm.within_targets(n)]
    parts = {n["name"]: {k: sum(results[n["name"]][l]["energy_parts"][k] for l in ORDER)
                         for k in results[n["name"]]["conv1"]["energy_parts"]} for n in pool}
    rows = []
    for k in next(iter(parts.values()), {}):
        best = [min(parts, key=lambda name: sum(v * (f if c == k else 1) for c, v in parts[name].items())) for f in (0.25, 4)]
        rows.append([k, *best])
    return rows


def markdown(nets, results, configs, counts, done, planned):
    ordered = sorted(nets, key=lambda n: n["cycles"])
    own = lambda n: results[n["name"]]
    convs = ("conv1", "conv2", "conv3")
    picks, front = fm.finalists(candidates(nets))
    on_front = {n["name"] for n in front}
    out = ["# TinyCNV FPGA architecture exploration (XCZU9EG)", "",
           ("Generated by `timeloop/scripts/summarize_dse.py`; method in [MILESTONE_2_PLAN.md](../../../docs/MILESTONE_2_PLAN.md). "
            "Cycles: Timeloop v3.0.3 plus the drain and tile overheads. Latency assumes 100 MHz, which no design here has "
            "been shown to reach. Energy: relative proxy for data movement, not FPGA energy. LUT, FF, BRAM and DSP: "
            "estimates, not synthesis results."), "",
           ("OS runs search loop order and tiling with pinned spatial factors. WS, IS and RS (row-stationary-inspired) runs "
            "evaluate one fixed mapping."), "",
           f"**{done} of {planned} planned runs are finished** (model version {fm.MODEL_VERSION})." + ("" if done == planned else
           " Tables below are incomplete and the finalists are provisional."), "",
           "## Screening", "",
           (f"{counts['total']:,} configurations evaluated; {counts['over_capacity']:,} exceed a device capacity and "
            f"{counts['over_preference']:,} more miss a design target (FF, BRAM, DSP or Conv2/Conv3 utilization)."), "",
           "## Finalists for synthesis", "",
           (f"Design targets: LUT and FF <= 35%, BRAM and DSP <= 25%, Conv2/Conv3 utilization >= 80%. Footprint is the "
            f"largest percentage of any resource. {len(front)} candidates are Pareto-optimal in (cycles, footprint, energy)."), ""]
    by_name = {n["name"]: n for n in nets}
    out += [table(["Finalist", "Role", "Cycles", "Latency us (100 MHz)", "Energy", "LUT %", "LUT % (PE x1.5)", "FF %",
                   "BRAM %", "DSP %", "Cycles at 10 cycles/tile"],
                  [[name, role, fmt(n["cycles"]), fmt(n["latency_us"], 1), fmt(n["energy"] / 1e6, 2) + " M",
                    *(fmt(float(n[k]), 1) for k in ("lut_pct", "lut_pct_pe_x1.5", "ff_pct", "bram_pct", "dsp_pct")),
                    fmt(n["cycles_overhead_10"])] for name, role in picks.items() for n in [by_name[name]]]), "",
            "## E1: complete designs", "",
            table(["Configuration", "Dataflow", "Array", "Lanes", "Multiplier", "Slots", "W port", "Drain/cycle", "Banks",
                   "Cycles", "vs model", "Util.", "Energy", "LUT %", "FF %", "BRAM %", "DSP %", "Footprint x cycles",
                   "Pareto", "Misses target"],
                  [[n["name"], n["dataflow"], f"{n['rows']}x{n['cols']}", f"{n['lanes']} {n['lane_mode']}", n["mult"],
                    fmt(n["slots"]), fmt(n["wbits"]), fmt(fm.drain_units(n)), fmt(n["feature_banks"]), fmt(n["cycles"]),
                    change(n["cycles"], n["analytic_cycles"]), fmt(n["util"], 2), fmt(n["energy"] / 1e6, 2) + " M",
                    *(fmt(float(n[k]), 1) for k in ("lut_pct", "ff_pct", "bram_pct", "dsp_pct")),
                    fmt(n["cycles"] * n["footprint"] / 1000, 1), "yes" if n["name"] in on_front else "",
                    "reference" if n["role"] == "reference" else misses(n)] for n in ordered]), "",
            "## Per-layer cycles and utilization", "",
            table(["Configuration", *[f"{l} cycles" for l in ORDER], *[f"{l} util." for l in ORDER]],
                  [[n["name"], *[fmt(own(n)[l]["cycles"]) for l in ORDER],
                    *[fmt(own(n)[l]["util"], 2) for l in ORDER]] for n in ordered]), "",
            "## Data movement (network totals)", "",
            table(["Configuration", "Weight reads (codes)", "Input reads (words)", "Weight reuse", "Input reuse",
                   "Peak weight b/cycle", "Peak input b/cycle", *(k.capitalize() for k in PARTS)],
                  [[n["name"], fmt(int(sum_layers(own(n), ORDER, "w_reads"))),
                    fmt(int(sum_layers(own(n), ORDER, "i_reads"))),
                    fmt(fm.TOTAL_MACS / sum_layers(own(n), ORDER, "w_reads"), 1),
                    fmt(fm.TOTAL_MACS / sum_layers(own(n), ORDER, "i_reads"), 1),
                    fmt(max(own(n)[l]["weight_bits_per_cycle"] for l in ORDER), 0),
                    fmt(max(own(n)[l]["input_bits_per_cycle"] for l in ORDER), 0),
                    *[f"{sum(own(n)[l]['energy_parts'][k] for l in ORDER) / n['energy']:.0%}" for k in PARTS]] for n in ordered]), "",
            "### Lowest-energy design if one coefficient class is wrong by 4x", "",
            table(["Class", "Class x0.25", "Class x4"], lowest_energy_under_scaling(nets, results)), ""]
    flows_ = fm.SPACE["dataflow"]
    rows, totals_rows = [], []
    for base in dict.fromkeys(info["base"] for info in configs.values() if info["role"] == "dataflow"):
        names = {configs[base]["config"]["dataflow"]: base}
        names |= {info["config"]["dataflow"]: name for name, info in configs.items()
                  if info["role"] == "dataflow" and info["base"] == base}
        runs = {df: results.get(names[df], {}) for df in flows_}
        for l in convs:
            rows.append([base, l, *(f"{runs[df][l]['cycles']:,} / {runs[df][l]['energy'] / fm.macs(l):.2f}" if l in runs[df] else "-"
                                    for df in flows_)])
        for df in flows_:
            cycles, energy = (sum_layers(runs[df], convs, k) for k in ("cycles", "energy"))
            row = fm.flat(fm.evaluate({**configs[names[df]]["config"], "mult": "lut"}))
            totals_rows.append([base, df, "-" if cycles is None else fmt(cycles), "-" if energy is None else fmt(energy / 1e6, 2) + " M",
                                *(fmt(row[k], 1) for k in ("lut_pct", "ff_pct", "bram_pct")),
                                "-" if cycles is None else fmt(cycles * fm.footprint(row) / 1000, 1)])
    out += ["## E2: the four dataflows on the same array", "",
            ("Equal rows, columns, lanes, weight port, drain and clock, with LUT multipliers throughout because DSP packing "
             "depends on the dataflow. Convolutions only: WS, IS and RS share one FC mapping. Cells: cycles / energy per MAC."), "",
            table(["Array", "Layer", *(df.upper() for df in flows_)], rows), "",
            "Conv1-3 totals with the resources each dataflow needs for the same multipliers:", "",
            table(["Array", "Dataflow", "Cycles", "Energy", "LUT %", "FF %", "BRAM %", "Footprint x cycles"], totals_rows), ""]
    layers, rows = (*convs, "fc1"), []
    for name, info in configs.items():
        if info["role"] != "sensitivity":
            continue
        new, old = results.get(name, {}), results.get(info["base"], {})
        res = [fm.evaluate(configs[c]["config"])["res"] for c in (name, info["base"])]
        rows.append([info["base"], info["variant"], *(change(new.get(l, {}).get("cycles"), old.get(l, {}).get("cycles"))
                                                      for l in layers),
                     *(change(sum_layers(new, layers, k), sum_layers(old, layers, k)) for k in ("cycles", "energy")),
                     *(change(res[0][k], res[1][k]) for k in ("lut", "ff", "bram36"))])
    out += ["## E3: can a finalist use smaller buffers or ports?", "", "Change against the base configuration.", "",
            table(["Base", "Variant", *layers, "All four cycles", "All four energy", "LUT", "FF", "BRAM"], rows)]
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
    own = {n["name"]: results[n["name"]] for n in nets}

    def scatter_front(xkey, xlabel, fname, front_keys, title):
        fig, ax = plt.subplots(figsize=(7.2, 4.6))
        ax.scatter([r[xkey] for r in pref], [r["latency_us"] for r in pref], s=3, color=gray, alpha=0.35,
                   linewidths=0, label="Screened Pareto points within design targets (model)")
        f = fm.pareto(front, front_keys)
        f = sorted(f, key=lambda r: r[xkey])
        ax.plot([r[xkey] for r in f], [r["latency_us"] for r in f], color=blue, lw=2,
                label="Two-objective front (model, all feasible)")
        ax.scatter([n[xkey] for n in nets], [n["latency_us"] for n in nets], s=46, color=orange, zorder=3,
                   edgecolors="white", linewidths=2, label="Shortlist and references (Timeloop)")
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
    scatter_front("energy_m", "Relative data-movement energy per image (M units, log)", "energy_latency.png",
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
        layers = results.get(name, {})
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
                  "padded_macs", "energy", "analytic_energy", "w_reads", "i_reads", "weight_reuse", "input_reuse",
                  "weight_bits_per_cycle", "input_bits_per_cycle", "tiles"]
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for name, layers in sorted(results.items()):
            for l in (l for l in ORDER if l in layers):
                writer.writerow({"config": name, "dataflow": configs[name]["config"]["dataflow"], "layer": l,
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
