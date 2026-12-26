#!/usr/bin/env python3
"""Chip-aware design space exploration of the TinyCNV accelerator: one configuration file, one command.

  explore.py            screen, Timeloop runs that are still missing, report
  explore.py screen     analytical part only (under four minutes, then seconds from a cache in build/)
  explore.py run        missing Timeloop runs, then the report (interrupt and repeat at will)
  explore.py report     rebuild the report from finished runs

1. Screen: fpga_model.py evaluates every combination in explore.toml with its best mapping per layer. Designs above a
   device capacity are rejected.
2. Rank: score = time^a * energy^b * area^c. Area is the use of the scarcest resource relative to AMD's guideline.
3. Shortlist: costs and clocks are drawn at random from the assumption ranges. The design with the lowest expected loss
   comes first; each further design is the one that best covers the draws in which the others lose.
4. Timeloop: the mapping of every layer is checked, and for the first designs also searched freely. A finished run of
   any earlier study with identical inputs is reused.
5. Report: ranking, Pareto front, layer results, bottlenecks, and shortlist.json for experiments/synthesis/run.py."""

import argparse
import csv
import fcntl
import functools
import hashlib
import itertools
import json
import math
import multiprocessing
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fpga_arch as fa
import fpga_model as fm
import run_m2
import summarize_dse as sd

ROOT, STUDY = fa.ROOT, "explore"
OUT = ROOT.parent / "results/timeloop" / STUDY
EARLIER = ("m2", "m2_audit")  # studies whose finished runs may be reused
SETTINGS = tomllib.loads((ROOT / "explore.toml").read_text())
SPACE, ASSUME = SETTINGS["space"], SETTINGS["assumptions"]
RESOURCES = ("lut", "ff", "bram36", "dsp")
FIELDS = ["df", "mult", "rows", "cols", "lanes", "crs", "nibble", "slots", "wbits", "drain", "pow2", "cycles", "tiles", "energy", "lut_pe",
          *RESOURCES, "banks"]
CONVS = ("conv1", "conv2", "conv3")
SCREEN_MARGIN = 1.6  # keep designs this far above the LUT capacity: a low cost draw can make them fit


# --- 1. Screen ----------------------------------------------------------------------------------------
PACKED = {"cascade": "dsp4", "cascade2": "dsp2"}  # multiplier types that fpga_model knows without the cascade


def cascade_pe(lanes, slots, products=4, dataflow="os"):
    """LUTs of a PE whose packed DSPs add in the DSP cascade and unpack once per nine lanes.

    A field is 11 bits: nine W4 x A4 products reach 9 x 7 x 15 = 945 < 1,024, ten do not fit. 11 LUTs of field correction per
    cascade, 13-bit adders joining cascades, accumulator, slots, control and 10 LUTs of input skew. An estimate.
    Two products leave 22-bit fields, so one cascade holds all lanes. ws, is and rs add into a partial-sum chain instead of slots."""
    chains = math.ceil(lanes / 9) if products == 4 else 1
    store = 18 + (18 * math.ceil(slots / 4) if slots > 1 else 0) + 4 if dataflow == "os" else 18
    return chains * 11 + (chains - 1) * 13 + store + 10


def modelled(cfg):
    """The same design for fpga_model and fpga_arch, which do not know the cascade: it changes LUTs, not cycles or accesses."""
    return {**cfg, "mult": PACKED.get(cfg["mult"], cfg["mult"])}


def resources(cfg, perfs):
    """fpga_model.resources, extended by the DSP-cascade PE and by rs PEs that need no selection and storage of kernel taps."""
    q, pes = fm.resources(modelled(cfg), perfs), cfg["rows"] * cfg["cols"]
    pe, bits = q["lut_pe_total"] / pes, 12 if cfg["conv1"] == "wide" else 8
    sweeps = cfg["dataflow"] == "rs" and any(p["hold"] > 1 for p in perfs.values())  # taps in turn: 3:1 selection and a local sum
    if cfg["mult"] in PACKED:
        pe = cascade_pe(cfg["lanes"], cfg["slots"], 4 if cfg["mult"] == "cascade" else 2, cfg["dataflow"]) + (cfg["lanes"] * bits + 18 if sweeps else 0)
    elif cfg["dataflow"] == "rs" and not sweeps:
        pe -= cfg["lanes"] * bits + 18
    ff = q["ff"]
    if cfg["dataflow"] == "rs" and not sweeps:  # lanes cover the kernel row: a double-buffered weight and one input each, no local sum
        ff -= pes * (cfg["lanes"] * (4 * fm.WEIGHT_BITS + 2 * (bits - fm.WEIGHT_BITS)) + fm.PSUM_BITS)
    return q | {"lut": round(q["lut"] - q["lut_pe_total"] + pes * pe), "lut_pe_total": pes * pe, "ff": ff}


def evaluate_group(base):
    """All buffer, port and banking variants of one array. Returns (number evaluated, designs worth keeping)."""
    cfg = dict(zip(("dataflow", "mult", "rows", "cols", "lanes", "lane_mode", "conv1"), base, strict=True))
    cfg |= {"overlap": True, "wstore": "bram", "fbw": 1}
    model = modelled(cfg)
    if (cfg["dataflow"] == "rs" and cfg["rows"] < 3) or not fm.valid_primary(model):
        return 0, []
    out, count = [], 0
    for s, w, d in itertools.product(SPACE["slots"] if cfg["dataflow"] == "os" else [1], SPACE["weight_port_bits"], SPACE["drain"]):
        r = fm.evaluate({**model, "slots": s, "wbits": w, "drain": d, "banks": "exact"})
        for banks in SPACE["banks"]:
            count += 1
            q = resources({**cfg, "slots": s, "wbits": w, "drain": d, "banks": banks}, r["perfs"])
            if (q["lut"] <= SCREEN_MARGIN * fm.DEVICE["lut"] and q["lutram"] <= fm.DEVICE["lutram_luts"]
                    and all(q[k] <= fm.DEVICE[k] for k in ("ff", "bram36", "dsp"))):
                out.append((SPACE["dataflow"].index(cfg["dataflow"]), SPACE["multiplier"].index(cfg["mult"]), cfg["rows"], cfg["cols"], cfg["lanes"],
                            cfg["lane_mode"] == "crs", cfg["conv1"] == "nibble", s, w, SPACE["drain"].index(d), banks == "pow2", r["cycles"],
                            sum(p["tiles"] for p in r["perfs"].values()), r["energy"], q["lut_pe_total"], *(q[k] for k in RESOURCES), q["feature_banks"]))
    return count, np.array(out, np.float32) if out else []


def screen_space():
    """Columns of every design that could fit the device, and the number of evaluated combinations."""
    key = hashlib.sha256((json.dumps([SPACE, ASSUME["cycles_per_tile"][1], FIELDS]) + Path(fm.__file__).read_text()
                          + Path(__file__).read_text().split("# --- 2. Rank")[0]).encode()).hexdigest()[:12]
    cache = ROOT.parent / f"build/explore_{key}.npz"
    if not cache.exists():
        low, high = SPACE["multipliers"]
        bases = [b for b in itertools.product(*(SPACE[k] for k in ("dataflow", "multiplier", "rows", "cols", "lanes")), ("c", "crs"), ("wide", "nibble"))
                 if low <= b[2] * b[3] * b[4] <= high and (b[1] == "lut" or b[6] == "nibble") and not (b[1] in PACKED and b[4] == 1)]
        print(f"screening {len(bases):,} arrays", flush=True)
        with multiprocessing.Pool() as pool:
            parts = pool.map(evaluate_group, bases, chunksize=32)
        cache.parent.mkdir(exist_ok=True)
        np.savez(cache, data=np.concatenate([p for _, p in parts if len(p)]), count=sum(n for n, _ in parts))
    with np.load(cache) as saved:
        return {f: saved["data"][:, i] for i, f in enumerate(FIELDS)}, int(saved["count"])


# --- 2. Rank ------------------------------------------------------------------------------------------
def is_cascade(mult):
    return np.isin(mult, [i for i, m in enumerate(SPACE["multiplier"]) if m in PACKED])


def use_of_guideline(x, k=slice(None), pe=1.0, other=1.0):
    """Use of the scarcest resource, 1 = AMD's guideline. The factors scale the LUT estimate."""
    lut = x["lut_pe"][k] * pe + (x["lut"][k] - x["lut_pe"][k]) * other
    use = [100 * lut / fm.DEVICE["lut"] / SETTINGS["routable"]["lut"]]
    use += [100 * x[r][k] / fm.DEVICE[r] / SETTINGS["routable"][r] for r in RESOURCES[1:]]
    return np.maximum.reduce(use)


def slowdown(x, k, fanout, banks):
    side = np.maximum(np.log2(np.maximum(x["rows"][k], x["cols"][k]) / 8), 0)
    return 1 + fanout * side + banks * np.maximum(np.log2(np.maximum(x["banks"][k], 1) / 8), 0)


def score(time, energy, area, w=None):
    w = w or SETTINGS["objective"]
    return time ** w["latency"] * energy ** w["energy"] * area ** w["area"]


def nominal(x, k=slice(None)):
    """(time in cycles at the reference clock, area) with nominal assumptions."""
    time = x["cycles"][k] * slowdown(x, k, ASSUME["clock_loss_fanout"][1], ASSUME["clock_loss_banks"][1])
    pe = np.where(is_cascade(x["mult"][k]), ASSUME["cascade_lut_factor"][1], 1) * ASSUME["pe_lut_factor"][1]
    return time, use_of_guideline(x, k, pe, ASSUME["other_lut_factor"][1])


def best_per_group(x, keys, values, allowed):
    """Index of the lowest value in every group of equal keys, best group first."""
    k = np.flatnonzero(allowed)
    k = k[np.argsort(values[k], kind="stable")]
    _, first = np.unique(np.stack([x[f][k] for f in keys]), axis=1, return_index=True)
    return k[np.sort(first)]


def pareto_mask(points):
    """Non-dominated rows (all columns smaller is better)."""
    order, keep = np.lexsort(points.T[::-1]), np.zeros(len(points), bool)
    front = np.empty((0, points.shape[1]))
    for i in order:
        if not (front <= points[i]).all(1).any():
            front, keep[i] = np.vstack([front, points[i]]), True
    return keep


# --- 3. Shortlist -------------------------------------------------------------------------------------
def random_scores(x, k):
    """Score of every design k in each random draw; infinite above the guideline."""
    rng, rows = np.random.default_rng(1), []
    df, cascade = x["df"][k].astype(int), is_cascade(x["mult"][k])

    def draw(name, size=None, log=True):
        low, mid, high = ASSUME[name]
        return np.exp(rng.triangular(*np.log([low, mid, high]), size)) if log else rng.triangular(low, mid, high, size)

    for _ in range(SETTINGS["shortlist"]["draws"]):
        pe = draw("pe_lut_factor", len(SPACE["dataflow"]))[df] * np.where(cascade, draw("cascade_lut_factor"), 1)
        area = use_of_guideline(x, k, pe, draw("other_lut_factor", len(SPACE["dataflow"]))[df])
        time = x["cycles"][k] + (draw("cycles_per_tile", log=False) - ASSUME["cycles_per_tile"][1]) * x["tiles"][k]
        time = time * slowdown(x, k, draw("clock_loss_fanout", log=False), draw("clock_loss_banks", log=False))
        rows.append(np.where(area <= 1, score(time, x["energy"][k], area), np.inf))
    return np.array(rows)


def losses(scores):
    """Relative loss against the best design of each draw; designs over the guideline lose 100%."""
    return np.minimum(scores / scores.min(1, keepdims=True) - 1, 1)


def portfolio(loss):
    """Greedy set of designs: each addition lowers the expected loss most, given that synthesis then picks the best of the set."""
    limits, covered, chosen, history = SETTINGS["shortlist"], np.full(len(loss), 1.0), [], []
    while len(chosen) < limits["max_designs"]:
        expected = np.minimum(loss, covered[:, None]).mean(0)
        i = int(expected.argmin())
        if chosen and covered.mean() - expected[i] < limits["min_gain"]:
            break
        covered = np.minimum(covered, loss[:, i])
        chosen.append(i)
        history.append(float(covered.mean()))
    return chosen, history


def extra_designs(names, x, k, value, chosen):
    """Positions in k of the best variant of every named array, e.g. "rs 48x8x12", that is not chosen yet."""
    out = []
    for name in names:
        df, size = name.split()
        rows, cols, lanes = map(int, size.split("x"))
        found = np.flatnonzero((x["df"][k] == SPACE["dataflow"].index(df)) & (x["rows"][k] == rows) & (x["cols"][k] == cols) & (x["lanes"][k] == lanes))
        if not len(found):
            sys.exit(f"explore.toml: extra design {name} is outside the search space or does not fit the device")
        if not set(found) & {*chosen, *out}:
            out.append(int(found[value[k[found]].argmin()]))
    return out


def config(x, i):
    return {**fm.DEFAULTS, "dataflow": SPACE["dataflow"][int(x["df"][i])], "mult": SPACE["multiplier"][int(x["mult"][i])],
            **{k: int(x[k][i]) for k in ("rows", "cols", "lanes", "slots", "wbits")}, "lane_mode": "crs" if x["crs"][i] else "c",
            "conv1": "nibble" if x["nibble"][i] else "wide", "drain": SPACE["drain"][int(x["drain"][i])], "overlap": True,
            "banks": "pow2" if x["pow2"][i] else "exact"}


def shape(cfg):
    return "{rows}x{cols}x{lanes}".format(**cfg)


# --- 4. Timeloop --------------------------------------------------------------------------------------
def divisors(n):
    return [d for d in range(1, n + 1) if n % d == 0]


@functools.cache
def best_parallelism(array, layer):
    """Largest fraction of multipliers that any exact unrolling keeps busy; lanes only reduce C, R and S."""
    l, (rows, cols, lanes) = fm.LAYERS[layer], array

    @functools.cache
    def fill(limits, sizes):
        """Largest product per axis: every dimension size splits into one factor per axis."""
        if not sizes:
            return 1
        x, y = limits
        return max(a * b * fill((x // a, y // b), sizes[1:]) for a in divisors(sizes[0]) if a <= x for b in divisors(sizes[0] // a) if b <= y)

    best = 0
    for c, r, s in itertools.product(divisors(l["C"]), divisors(l["R"]), divisors(l["S"])):
        if c * r * s <= lanes:
            rest = tuple(n for n in (l["M"], l["P"], l["Q"], l["C"] // c, l["R"] // r, l["S"] // s) if n > 1)
            best = max(best, c * r * s * fill((cols, rows), rest))
    return best / (rows * cols * lanes)


def free_arch(cfg):
    """The template with an optional AccBuf; feature reads and AccBuf banks do not throttle."""
    pes = cfg["rows"] * cfg["cols"]
    text = fa.arch_yaml({**cfg, "dataflow": "ws"}, 4)
    text, a = re.subn(r"(name: FeatureBuf[\s\S]*?read_bandwidth: )\d+", rf"\g<1>{2 * pes * cfg['lanes']}", text, count=1)
    text, b = re.subn(r"(name: AccBuf[^\n]*\n[^\n]*\n\s*attributes: )\{[^}]*\}",
                      rf"\g<1>{{depth: 65536, width: 18, word-bits: 18, block-size: 1, read_bandwidth: {pes}, write_bandwidth: {pes}}}", text)
    text, c = re.subn(r"\d+ words of (\d+) bits per cycle to the array", r"words of \1 bits, reads not limited", text)  # counts a pinned mapping
    assert a == b == c == 1
    return text


def free_constraints(layer, array):
    """Timeloop chooses unrolling, loop order, tiling and where partial sums stay; lanes must reduce (one adder tree).

    The minimum parallelism removes mappings below 90% of the best possible utilization, so the search ranks the rest by EDP."""
    nibble = layer == "conv1"
    b = " B=1" if nibble else ""
    order = "permutation: C R S N " + ("B " if nibble else "") + "M P Q"
    one = f"factors: C=1 M=1 R=1 S=1 N=1 P=1 Q=1{b}, {order}"
    # With one column only the rows can take array factors, and only X the lanes. Saying so removes no valid mapping, but
    # random sampling would otherwise find a valid one less than once a minute.
    on_rows, on_lanes = (f", {order}, split: 0", f", {order}, split: {8 if nibble else 7}") if array[1] == 1 else ("", "")
    lanes = f"  - {{target: PsumRF, type: spatial, factors: M=1 N=1 P=1 Q=1{b}{on_lanes}}}\n" if array[2] > 1 else ""
    return f"""# Free mapping, any dataflow; see scripts/explore.py.
architecture_constraints:
  targets:
  - {{target: MainMemory, type: bypass, keep: [Weights, Inputs, Outputs]}}
  - {{target: MainMemory, type: temporal, {one}}}
  - {{target: WeightStore, type: bypass, keep: [Weights], bypass: [Inputs, Outputs]}}
  - {{target: WeightStore, type: temporal, {one}}}
  - {{target: FeatureBuf, type: bypass, keep: [Inputs, Outputs], bypass: [Weights]}}
  - {{target: FeatureBuf, type: temporal, factors: C=1 R=1 S=1 N=1{b}, {order}}}
  - {{target: AccBuf, type: bypass, bypass: [Weights, Inputs]}}
  - {{target: AccBuf, type: spatial, factors: N=1{b}{on_rows}}}
  - {{target: PsumRF, type: bypass, bypass: [Weights, Inputs]}}
{lanes}  - {{target: WeightReg, type: bypass, keep: [Weights], bypass: [Inputs, Outputs]}}
  - {{target: WeightReg, type: temporal, {one}}}
  - {{target: InputReg, type: bypass, keep: [Inputs], bypass: [Weights, Outputs]}}
  - {{target: InputReg, type: temporal, {one}}}
  - {{target: InputReg, type: parallelism, min: {math.floor(90 * best_parallelism(array, layer)) / 100}}}
"""


def searched_freely(flows, n):
    """Designs whose convolutions Timeloop also maps freely: the first ones, and the first of every dataflow."""
    return n < SETTINGS["shortlist"]["free_mapping"] or flows[n] not in flows[:n]


def write_runs(designs):
    """Timeloop inputs and runs.csv: every layer of every design pinned, and free convolutions for the first designs."""
    for kind in ("arch", "prob", "constraints"):  # generated files only
        shutil.rmtree(ROOT / kind / STUDY, ignore_errors=True)
    (ROOT / "constraints" / STUDY).mkdir(parents=True)
    fa.write_hardware(STUDY)
    tasks = []
    for n, d in enumerate(designs):
        cfg, name = modelled(d["config"]), d["name"]
        fa.write_config(name, cfg, STUDY)
        tasks += [{**t, "inputs": re.sub(r"(arch|prob|constraints)/m2/", rf"\1/{STUDY}/", t["inputs"])}
                  for t in fa.tasks_for("pinned", name, cfg, fm.LAYERS)]
        if (d["role"] == "extra" or searched_freely([e["config"]["dataflow"] for e in designs], n)) and cfg["conv1"] == "nibble":
            (ROOT / "arch" / STUDY / name / "free.yaml").write_text(free_arch(cfg))
            (ROOT / "arch" / STUDY / name / "free_ert.yaml").write_text(fa.ert_yaml({**cfg, "dataflow": "ws"}, 4))
            for layer in CONVS:
                run = fa.run_layer(cfg, layer)
                path = f"constraints/{STUDY}/{name}/free_{run}.yaml"
                (ROOT / path).write_text(free_constraints(layer, (cfg["rows"], cfg["cols"], cfg["lanes"])))
                inputs = [f"arch/{STUDY}/{name}/free.yaml", f"arch/{STUDY}/{name}/free_ert.yaml", f"prob/{run}.yaml", path,
                          f"mapper/mapper_free{'_conv1' if layer == 'conv1' else ''}.yaml"]
                tasks.append({"experiment": "free", "config": name, "dataflow": "any", "layer": run, "model_version": fm.MODEL_VERSION,
                              "inputs": ";".join(inputs), "output": f"searches/{name}/any/{run}"})
    with (OUT / "runs.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(tasks[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(tasks)


def planned():
    run_m2.OUT = OUT
    return list(csv.DictReader((OUT / "runs.csv").open()))


def reuse_finished():
    """Copy results of earlier studies whose inputs and model version are byte-identical."""
    known = {json.loads(p.read_text())["inputs_sha256"]: p.parent for study in EARLIER for p in (OUT.parent / study / "searches").rglob("done.json")}
    copied = 0
    for task in planned():
        if not run_m2.finished(task) and (source := known.get(run_m2.digest(task))):
            shutil.copytree(source, OUT / task["output"], dirs_exist_ok=True)
            copied += 1
    if copied:
        print(f"reused {copied} finished runs of earlier studies")


# --- 5. Report ----------------------------------------------------------------------------------------
@functools.cache
def fewest_cycles(dims, left):
    """Smallest product of the remaining loop lengths when `left` multipliers can still be spread over `dims`."""
    return min(q * fewest_cycles(dims[1:], left // f) for f, q in dims[0] if f <= left) if dims else 1


def mapping_bound(n, port):
    """Fewest cycles of any static mapping with n multipliers, whatever the dataflow or array shape, before any overhead."""
    total = 0
    for name, l in fm.LAYERS.items():
        kernel = [(1, 9), (2, 6), (3, 3), (4, 4), (6, 2), (9, 1)] if l["R"] == 3 else [(1, 1)]
        dims = [kernel, *(sorted({math.ceil(l[d] / q): q for q in {math.ceil(l[d] / f) for f in range(1, l[d] + 1)}}.items()) for d in "MCPQ"),
                [(1, 2), (2, 1)] if name == "conv1" else [(1, 1)]]
        cycles = fewest_cycles(tuple(map(tuple, sorted(dims, key=len))), n)
        total += cycles if name.startswith("conv") else max(cycles, math.ceil(l["M"] * l["C"] * 4 / port))
    return total


def placement(cfg, layer, m):
    """Unrolling and tiling of an output-stationary layer in loop names; the raw mapping for the other dataflows."""
    if cfg["dataflow"] != "os":
        side = lambda axis: " ".join(f"{d}{n}" for d, n in m[axis].items() if n > 1) or "-"
        return f"rows {side('Y')}; columns {side('X')}; lanes " + (" ".join(f"{d}{m[v]}" for d, v in (("C", "lc"), ("R", "lr"), ("S", "ls")) if m[v] > 1) or "-")
    text = lambda pairs: " ".join(f"{d}{n}" for d, n in pairs if n > 1) or "-"
    cols = [("M", m["cm"])] if layer.startswith("fc") else [("P", m["cp"]), ("Q", m["cq"])]
    return (f"rows {text([('M', m['rm']), ('P', m.get('rp', 1))])}; columns {text(cols)}; lanes {text([('C', m['lc']), ('R', m['lr']), ('S', m['ls'])])}; "
            f"{m['slots']} sums")


def unrolling(path):
    """Spatial factors of Timeloop's mapping, e.g. 'rows M32; columns Q2 C4; lanes R3 S3'."""
    level, found = "", {"rows": [], "columns": [], "lanes": []}
    for line in path.read_text().splitlines():
        if m := re.match(r"(\w+) \[", line):
            level = m[1]
        elif m := re.search(r"for (\w) in \[0:(\d+)\) \(Spatial-([XY])\)", line):
            found["lanes" if level == "PsumRF" else {"X": "columns", "Y": "rows"}[m[3]]].append(m[1] + m[2])
    return "; ".join(f"{axis} {' '.join(f)}" for axis, f in found.items() if f)


def table(header, rows):
    text = lambda v: f"{v:,.2f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v)
    return ["| " + " | ".join(map(str, header)) + " |", "| " + " | ".join("---" for _ in header) + " |",
            *("| " + " | ".join(text(v) for v in r) + " |" for r in rows), ""]


def layer_results(design):
    """Per layer: the model, the finished pinned run, and the finished free search."""
    cfg = modelled(design["config"])
    r, rows, n = fm.evaluate(cfg), [], cfg["rows"] * cfg["cols"] * cfg["lanes"]
    done = {(t["experiment"], sd.LAYER_OF[t["layer"]]): OUT / t["output"] for t in planned() if t["config"] == design["name"] and run_m2.finished(t)}
    for layer, p in r["perfs"].items():
        ideal, issued = fm.macs(layer) / n, fm.operations(cfg, layer) / n
        overhead = p["tiles"] * (fm.TILE_OVERHEAD + p["fill"])
        row = {"layer": layer, "mapping": placement(cfg, layer, p["mapping"]), "cycles": p["cycles"], "timeloop_cycles": "", "useful": ideal,
               "second_pass": issued - ideal, "idle": p["compute_cycles"] - issued, "tile_overhead": overhead,
               "stalls": p["cycles"] - p["compute_cycles"] - overhead, "utilization": ideal / p["cycles"], "limit": p["bound"],
               "energy_share": sum(r["energies"][layer].values()) / r["energy"], "energy_error": "", "free_cycles": "", "compute_cycles": p["compute_cycles"], "free_mapping": ""}
        if folder := done.get(("pinned", layer)):
            found = sd.layer_result(cfg, layer, sd.parse_run(folder / "timeloop-mapper.stats.txt"))
            row |= {"timeloop_cycles": found["cycles"], "energy_error": found["energy"] / found["analytic_energy"] - 1}
        if folder := done.get(("free", layer)):
            stats = (folder / "timeloop-mapper.stats.txt").read_text()
            row |= {"free_cycles": int(re.search(r"^Cycles: (\d+)", stats, re.MULTILINE)[1]), "free_mapping": unrolling(folder / "timeloop-mapper.map.txt")}
        rows.append(row)
    return rows


def summary_row(x, i):
    cfg, (time, area) = config(x, i), nominal(x, [i])
    n = cfg["rows"] * cfg["cols"] * cfg["lanes"]
    return {"design": f"{cfg['dataflow']} {shape(cfg)} {cfg['mult']}", "multipliers": n, "cycles": int(x["cycles"][i]), "relative_time": int(time[0]),
            "utilization": round(fm.TOTAL_MACS / float(x["cycles"][i]) / n, 3), "energy": round(float(x["energy"][i]) / 1e6, 2),
            **{f"{k}_pct": round(100 * float(x[k][i]) / fm.DEVICE[k], 1) for k in RESOURCES}, "guideline_use": round(float(area[0]), 2),
            "slots": cfg["slots"], "weight_port": cfg["wbits"], "drain": cfg["drain"], "banks": int(x["banks"][i])}


def compare_dataflows(x, p, k, scores, loss, time, area, value):
    """Every dataflow on its own: best design, Pareto front, time at equal area, and how it fares in the random draws."""
    names, out, fronts = SPACE["dataflow"], {"best": [], "front": [], "equal_area": [], "draws": []}, []
    group = {df: p[x["df"][p] == n] for n, df in enumerate(names)}
    for n, df in enumerate(names):
        g, own = group[df], np.flatnonzero(x["df"][k] == n)
        front = g[pareto_mask(np.stack([time[g], x["energy"][g], area[g]], 1))]
        front = front[np.argsort(value[front])]
        best, robust = summary_row(x, front[0]), own[loss[:, own].mean(0).argmin()]
        out["best"].append([df, len(g), len(front), best["design"], best["cycles"], best["utilization"], best["energy"], best["lut_pct"], best["dsp_pct"], best["bram36_pct"],
                            f"{100 * (value[front[0]] / value[p].min() - 1):.0f}%", summary_row(x, k[robust])["design"]])
        out["front"] += [[df, *(summary_row(x, i)[f] for f in ("design", "cycles", "energy", "lut_pct", "dsp_pct", "guideline_use"))] for i in front[:4]]
        fronts += [{"dataflow": df, **summary_row(x, i)} for i in front]
        best_draw, others = scores[:, own].min(1), scores[:, x["df"][k] != n].min(1)
        ratio = best_draw / others
        out["draws"].append([df, f"{100 * (ratio < 1).mean():.1f}%", *(f"{v:.2f}" for v in np.percentile(ratio, [5, 50, 95]))])
    for limit in (0.1, 0.2, 0.4, 0.6, 0.8, 1.0):
        row = [limit]
        for df in names:
            g = group[df][area[group[df]] <= limit]
            i = g[time[g].argmin()] if len(g) else None
            row.append("none" if i is None else f"{int(x['cycles'][i]):,} ({shape(config(x, i))} {config(x, i)['mult']})")
        out["equal_area"].append(row)
    return out, fronts


def screen():
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / ".lock").open("w") as guard:  # held by run_m2.py while it runs
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("Timeloop runs are active and read the inputs that a screen replaces: wait for them, then repeat")
    x, count = screen_space()
    time, area = nominal(x)
    fits = np.logical_and.reduce([x[k] <= fm.DEVICE[k] for k in RESOURCES])
    good = fits & (area <= 1)
    value = score(time, x["energy"], area)
    # Candidates for the random draws: the best variant of every array, dataflow and multiplier.
    k = best_per_group(x, ("df", "mult", "rows", "cols", "lanes"), np.where(area <= 1, value, value * 10), area <= SCREEN_MARGIN)
    scores = random_scores(x, k)
    loss = losses(scores)
    expected, wins = loss.mean(0), np.bincount(loss.argmin(1), minlength=len(k)) / len(loss)
    chosen, history = portfolio(loss)
    picks = [(j, "candidate", left) for j, left in zip(chosen, history, strict=True)]
    # The strongest designs of every other dataflow, judged against their own dataflow only.
    for df in range(len(SPACE["dataflow"])):
        own = np.flatnonzero(x["df"][k] == df)
        if not (x["df"][k[chosen]] == df).any():
            picks += [(own[j], "challenger", None) for j in portfolio(losses(scores[:, own]))[0][:SETTINGS["shortlist"]["challengers"]]]
    picks += [(j, "extra", None) for j in extra_designs(SETTINGS["shortlist"]["extra"], x, k, value, [j for j, *_ in picks])]
    designs = []
    for number, (j, role, left) in enumerate(picks, 1):
        cfg = config(x, k[j])
        perfs = fm.evaluate(modelled(cfg))["perfs"]
        q = resources(cfg, perfs)
        designs.append({"name": fm.name_of(modelled(cfg)), "priority": number, "role": role, "expected_loss": round(float(expected[j]), 4), "wins": round(float(wins[j]), 3),
                        "loss_of_set": None if left is None else round(left, 4), "config": cfg, "window": max((p["window"] for p in perfs.values()), key=math.prod),
                        "bank_bits": q["bank_bits"], **summary_row(x, k[j])})
    assert len({d["name"] for d in designs}) == len(designs)
    (OUT / "shortlist.json").write_text(json.dumps(designs, indent=2) + "\n")
    write_runs(designs)
    # Pareto front over arrays: the variant with the best score represents each array.
    p = best_per_group(x, ("df", "mult", "rows", "cols", "lanes"), value, good)
    front = p[pareto_mask(np.stack([time[p], x["energy"][p], area[p]], 1))]
    front = front[np.argsort(time[front])]
    rows = [summary_row(x, i) for i in front]
    with (OUT / "pareto.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    dataflows, fronts = compare_dataflows(x, p, k, scores, loss, time, area, value)
    with (OUT / "pareto_by_dataflow.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fronts[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(fronts)
    objective = SETTINGS["objective"]
    ranking = np.argsort(expected)[:10]
    preferences = []
    for c, e in [(0, 0), (0.25, 0.25), (0.5, 0), (0.5, 0.25), (0.5, 0.5), (0.75, 0.25), (1, 0.25)]:
        v = np.where(good, score(time, x["energy"], area, {"latency": 1, "energy": e, "area": c}), np.inf)
        preferences.append([c, e, *(summary_row(x, int(v.argmin()))[f] for f in ("design", "cycles", "energy", "dsp_pct", "lut_pct", "guideline_use"))])
    family = []
    for keys in (("df",), ("mult",)):
        for i in best_per_group(x, keys, value, good):
            s = summary_row(x, i)
            label = SPACE["dataflow"][int(x["df"][i])] if keys == ("df",) else SPACE["multiplier"][int(x["mult"][i])]
            family.append([label, s["design"], s["cycles"], s["energy"], s["dsp_pct"], s["lut_pct"], f"{100 * (value[i] / value[good].min() - 1):.0f}%"])
    first_sweep = good & (x["df"] == 0) & (x["rows"] == 32) & (x["cols"] == 8) & (x["lanes"] == 9) & (x["mult"] == SPACE["multiplier"].index("dsp4"))
    if first_sweep.any():
        i = int(np.where(first_sweep, value, np.inf).argmin())
        s = summary_row(x, i)
        family.append(["first sweep's choice", s["design"], s["cycles"], s["energy"], s["dsp_pct"], s["lut_pct"], f"{100 * (value[i] / value[good].min() - 1):.0f}%"])
    state = {"evaluated": count, "kept": len(x["df"]), "fits": int(fits.sum()), "good": int(good.sum()), "arrays": len(p), "front": len(front),
             "objective": objective, "dataflows": dataflows, "preferences": preferences, "family": family,
             "ranking": [[f"{100 * expected[i]:.1f}%", f"{100 * wins[i]:.0f}%", *(summary_row(x, k[i])[f] for f in (
                 "design", "cycles", "utilization", "energy", "lut_pct", "dsp_pct", "bram36_pct", "banks"))] for i in ranking],
             "cloud": [[round(float(area[i]), 4), round(float(time[i]))] for i in p[:: max(1, len(p) // 3000)]],
             "line": [[round(float(area[i]), 4), round(float(time[i]))] for i in p[pareto_mask(np.stack([time[p], area[p]], 1))]]}
    (OUT / "screen.json").write_text(json.dumps(state) + "\n")
    print(f"{count:,} designs evaluated, {state['fits']:,} fit the device, {state['good']:,} within the guidelines; shortlist: "
          + ", ".join(d["design"] for d in designs))


def plot(state, designs):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ink, muted = "#191919", "#666666"
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": "#c2c2c2", "axes.labelcolor": muted, "xtick.color": muted, "ytick.color": muted, "axes.grid": True,
                         "grid.color": "#e7e7e7", "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False, "text.color": ink})
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    ax.scatter(*zip(*state["cloud"], strict=True), s=5, color="#b5b5b5", alpha=0.4, linewidths=0, label="Screened arrays, best variant each")
    ax.plot(*zip(*sorted(state["line"]), strict=True), color="#257de0", lw=2, label="Pareto front, time against area")
    ax.scatter([d["guideline_use"] for d in designs], [d["relative_time"] for d in designs], s=50, color="#f47230", edgecolors="white", linewidths=2, zorder=3,
               label="Shortlist")
    for d in designs:
        ax.annotate(shape(d["config"]), (d["guideline_use"], d["relative_time"]), xytext=(7, -3), textcoords="offset points", fontsize=8)
    ax.set(yscale="log", ylim=(min(t for _, t in state["line"]) * 0.8, 30000), xlim=(0, 1),
           xlabel="Use of the scarcest resource (1 = AMD guideline)", ylabel="Cycles per image, scaled by estimated clock loss (log)")
    ax.set_title("Time against area on XCZU9EG (model estimates)", loc="left", fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "pareto.png", dpi=160)


def report():
    state, designs = json.loads((OUT / "screen.json").read_text()), json.loads((OUT / "shortlist.json").read_text())
    tasks = planned()
    done = [t for t in tasks if run_m2.finished(t)]
    layers = {d["name"]: layer_results(d) for d in designs}
    with (OUT / "layers.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["design", *layers[designs[0]["name"]][0]], lineterminator="\n")
        writer.writeheader()
        writer.writerows({"design": n, **{k: round(v, 4) if isinstance(v, float) else v for k, v in r.items()}} for n, rows in layers.items() for r in rows)
    plot(state, designs)
    first, w, routable = designs[0], state["objective"], SETTINGS["routable"]
    cfg = first["config"]
    pct = lambda d: f"{d['lut_pct']:.0f} / {d['ff_pct']:.0f} / {d['bram36_pct']:.0f} / {d['dsp_pct']:.0f}"
    out = ["# Architecture exploration", "",
           ("Generated by `timeloop/scripts/explore.py` from `timeloop/explore.toml`; method in [SWEEP_GUIDE.md](../../../docs/SWEEP_GUIDE.md). Cycles, LUTs, "
            "clock losses and energy are model estimates. Energy is a relative proxy."), "",
           f"**{len(done)} of {len(tasks)} Timeloop runs are finished.**", "",
           "## Proposed architecture (provisional until synthesis)", "",
           *table(["Property", "Value"], [
               ["Dataflow", {"os": "Output stationary", "ws": "Weight stationary", "is": "Input stationary", "rs": "Row stationary"}[cfg["dataflow"]]], ["Array", f"{cfg['rows']} rows x {cfg['cols']} columns, {cfg['lanes']} multipliers per PE ({first['multipliers']:,})"],
               ["Multipliers", {"cascade": "Four W4 x A4 products per DSP, added in the DSP cascade", "cascade2": "Two products per DSP, added in the DSP cascade", "dsp4": "Four W4 x A4 products per DSP", "dsp2": "Two products per DSP", "lut": "LUTs"}[cfg["mult"]]],
               ["Partial sums per PE", f"{cfg['slots']}, double-buffered"], ["Weight port", f"{cfg['wbits']:,} bits per cycle"],
               ["Feature banks", f"{first['banks']}, window {first['window'][0]} x {first['window'][1]}, {first['bank_bits']} bits each"],
               ["Drain", {"row": "One output", "row2": "Two outputs", "row4": "Four outputs"}[cfg["drain"]] + " per row and cycle, overlapped with computation"],
               ["Conv1", "Two 4-bit passes" if cfg["conv1"] == "nibble" else "8-bit multipliers"],
               ["Estimate", f"{first['cycles']:,} cycles per image; LUT / FF / BRAM / DSP {pct(first)} %"],
               ["Expected loss", f"{100 * first['expected_loss']:.0f}% against the best design of each random draw"]]),
           "## Limits, assumptions and preferences", "",
           *table(["Kind", "What", "Effect"], [
               ["Hard limit", "Device capacity of " + SETTINGS["device"]["part"], f"{state['evaluated']:,} designs evaluated, {state['fits']:,} fit"],
               ["Assumption", "AMD guideline: " + ", ".join(f"{k.upper()} {v}%" for k, v in routable.items()), f"{state['good']:,} remain ({state['arrays']:,} arrays), {state['front']} on the Pareto front"],
               ["Assumption", "Ranges for LUT cost, pipeline latency and clock loss", "Drive the shortlist; replaced by synthesis"],
               ["Preference", f"time^{w['latency']:g} x energy^{w['energy']:g} x area^{w['area']:g}", "Selects a point on the front; see the last table"]]),
           "## Shortlist", "", ("Candidates of any dataflow together cover the uncertainty: `Loss of set` is the expected loss if synthesis reveals the best design of this row and the "
             "rows above. A challenger is the strongest design of a dataflow without a candidate; Timeloop checks it in the same way. "
             "An extra design is named in `explore.toml`; it does not take part in the selection."), "",
           *table(["Priority", "Role", "Design", "Cycles", "MAC utilization %", "Energy proxy", "LUT / FF / BRAM / DSP %", "Feature banks", "Expected loss %", "Loss of set %"],
                  [[d["priority"], d["role"], d["design"], d["cycles"], f"{100 * d['utilization']:.0f}", d["energy"], pct(d), d["banks"], f"{100 * d['expected_loss']:.1f}", "-" if d["loss_of_set"] is None else f"{100 * d['loss_of_set']:.1f}"] for d in designs]),
           "![Time against area](pareto.png)", "", "All Pareto-optimal arrays: [pareto.csv](pareto.csv).", ""]
    for d in designs:
        rows, n = layers[d["name"]], d["multipliers"]
        total = sum(r["cycles"] for r in rows)
        bound = mapping_bound(n, d["config"]["wbits"])
        out += [f"## {d['priority']}. {d['design']}: layer results", "",
                *table(["Layer", "Mapping", "Cycles, model", "Cycles, Timeloop", "MAC utilization %", "Useful", "Second 4-bit pass", "Idle multipliers", "Tile overhead", "Stalls and drain", "Limited by", "Energy %"],
                       [[r["layer"], r["mapping"], r["cycles"], r["timeloop_cycles"] or "not run", f"{100 * r['utilization']:.0f}", *(round(r[k]) for k in ("useful", "second_pass", "idle", "tile_overhead", "stalls")),
                         r["limit"], f"{100 * r['energy_share']:.0f}"] for r in rows]
                       + [["**Total**", "", total, sum(r["timeloop_cycles"] for r in rows) if all(r["timeloop_cycles"] for r in rows) else "incomplete",
                           f"{100 * fm.TOTAL_MACS / total / n:.0f}", *(round(sum(r[k] for r in rows)) for k in ("useful", "second_pass", "idle", "tile_overhead", "stalls")), "", 100]]),
                f"No static mapping of any dataflow with {n:,} multipliers and this weight port can take fewer than {bound:,} cycles, before overheads.", ""]
        if free := [r for r in rows if r["free_cycles"]]:
            gain = sum(max(0, r["compute_cycles"] - r["free_cycles"]) for r in free)
            out += [*table(["Layer", "Compute cycles, our mapping", "Compute cycles, Timeloop's choice", "Timeloop's unrolling"],
                           [[r["layer"], r["compute_cycles"], r["free_cycles"], r["free_mapping"]] for r in free]),
                    (f"Free mappings would save {gain} cycles ({100 * gain / total:.1f}% of the image) before banking costs, on {len(free)} of 3 layers searched. This bounds cycles only: free mappings may leave "
                    "partial sums without a store, so their unrolling is not a design. For buildable ones see `open_search.py`."), ""]
    checked = {}
    for r in csv.DictReader((OUT.parent / "m2/network.csv").open()):
        checked.setdefault(r["dataflow"], []).append(abs(float(r["cycles"]) / float(r["analytic_cycles"]) - 1))
    flows = state["dataflows"]
    out += ["## Each dataflow on its own", "", "Same grid, multiplier types, ports, limits and cost ranges for every dataflow. `Worse` compares nominal scores with the best design of all.", "",
            *table(["Dataflow", "Arrays", "On its front", "Best design", "Cycles", "Utilization", "Energy proxy", "LUT %", "DSP %", "BRAM %", "Worse", "Lowest expected loss"], flows["best"]),
            "Fewest cycles (scaled by clock loss) at equal use of the scarcest resource, 1 = AMD guideline:", "", *table(["Use up to", *SPACE["dataflow"]], flows["equal_area"]),
            "Random draws: score of the best design of the dataflow divided by the best of all others. Below 1 it wins.", "",
            *table(["Dataflow", "Wins", "5th percentile", "Median", "95th percentile"], flows["draws"]),
            "First four designs of each front by score; all in [pareto_by_dataflow.csv](pareto_by_dataflow.csv).", "",
            *table(["Dataflow", "Design", "Cycles", "Energy proxy", "LUT %", "DSP %", "Guideline use"], flows["front"])]
    out += ["## Check of the model by the first sweep", "",
            ("Network cycles of complete designs already run in Timeloop ([summary](../m2/summary.md)). The mappings were pinned: this checks the arithmetic of "
             "the screen for every dataflow, not that a mapping is optimal."), "",
            *table(["Dataflow", "Designs", "Largest cycle error"], [[df, len(e), f"{100 * max(e):.2f}%"] for df, e in checked.items()])]
    out += ["## Ranking under random assumptions", "", f"{SETTINGS['shortlist']['draws']} draws. `Best in` is the share of draws that the design wins.", "",
            *table(["Expected loss", "Best in", "Design", "Cycles", "Utilization", "Energy proxy", "LUT %", "DSP %", "BRAM %", "Feature banks"], state["ranking"]),
            "## Best design of each alternative (nominal assumptions)", "", *table(["Alternative", "Design", "Cycles", "Energy proxy", "DSP %", "LUT %", "Worse score than the best"], state["family"]),
            "## Effect of the preferences (nominal assumptions)", "", "An area exponent of 0.5 accepts 1% more area for at least 0.5% less time.", "",
            *table(["Area exponent", "Energy exponent", "Best design", "Cycles", "Energy proxy", "DSP %", "LUT %", "Guideline use"], state["preferences"])]
    (OUT / "report.md").write_text("\n".join(out) + "\n")
    print(f"{len(done)} of {len(tasks)} Timeloop runs finished; wrote {OUT / 'report.md'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("stage", nargs="?", choices=["all", "screen", "run", "report"], default="all")
    parser.add_argument("--jobs", type=int, default=2, help="Timeloop searches at a time")
    args = parser.parse_args()
    if {k: v for k, v in SETTINGS["device"].items() if k != "part"} != {k: fm.DEVICE[k] for k in (*RESOURCES, "lutram_luts")}:
        sys.exit("explore.toml describes another device than fpga_model.py")
    fm.TILE_OVERHEAD, fm.FLEXIBLE_ROWS = ASSUME["cycles_per_tile"][1], True  # inherited by the worker processes
    if args.stage in ("all", "screen"):
        screen()
    reuse_finished()
    code = 0
    if args.stage in ("all", "run"):
        code = subprocess.run([sys.executable, str(ROOT / "scripts/run_m2.py"), "--study", STUDY, "--no-summary", "--jobs", str(args.jobs)], check=False).returncode
    report()
    sys.exit(code)


if __name__ == "__main__":
    main()
