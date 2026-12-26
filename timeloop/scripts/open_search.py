#!/usr/bin/env python3
"""Open-dataflow Timeloop search, ranked by what the FPGA can build. Settings: open.toml.

  open_search.py            missing searches, then the report (interrupt and repeat at will)
  open_search.py report     rank the logged mappings again

Timeloop samples mappings of Conv1-3 without a dataflow and logs all of them. This script keeps the buildable ones and scores them with
the objective and resource model of explore.py: time^a * energy^b * area^c. Per array it reports the best design with partial sums in the
PEs and the best with partial sums in banks, since one array cannot switch between the two."""

import hashlib
import itertools
import json
import math
import re
import shutil
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor

import explore as ex
import fpga_arch as fa
import fpga_model as fm
import run_m2

OUT = ex.ROOT.parent / "results/timeloop/open"
OPEN = tomllib.loads((ex.ROOT / "open.toml").read_text())
MAPPER = """mapper:
  algorithm: random-pruned
  optimization-metrics: [delay, energy]
  num-threads: 1
  timeout: 0
  search-size: 0
  victory-condition: 0
  max-permutations-per-if-visit: 2
  log-suboptimal: true
  live-status: false
"""
REDUCED, KEEP = "CRSB", 12  # loops that add into the same output; candidates per layer that enter the combination


def config(array):
    return {**fm.DEFAULTS, **dict(zip(("rows", "cols", "lanes"), array, strict=True)), "mult": "dsp4", "lane_mode": "crs", "conv1": "nibble", "slots": 8, "wbits": 4096,
            "drain": "row4", "overlap": True}


def parse(line):
    """Levels of a logged mapping, outermost first: name -> (kept tensors, [(dimension, factor, axis)]), and energy per operation."""
    levels = {int(n): (kept, [(d, int(f), axis) for d, f, axis in re.findall(r"([A-Z])(\d+)([XY]?)", loops)])
              for n, kept, loops in re.findall(r"L(\d)\[(\w*)\]([^-]*)", line)}
    return {"feature": levels[4], "bank": levels[3], "pe": levels[2]}, float(re.search(r"pJ/Compute =\s*([\d.]+)", line)[1])


def product(loops, dims, spatial):
    return math.prod(f for d, f, axis in loops if d in dims and bool(axis) == spatial)


def analyse(cfg, layer, levels):
    """Cycles and hardware needs of one mapping by the rules of fpga_model.layer_perf, or None if it cannot be built."""
    l, (_, outer), (bank_keeps, array), (pe_keeps, inner) = fm.LAYERS[layer], *levels.values()
    in_bank = "O" in bank_keeps
    # Unfinished 18-bit sums must not reach the 4-bit feature memory: they stay in banks, or in PEs that finish them alone.
    if not in_bank and ("O" not in pe_keeps or any(d in REDUCED and f > 1 for d, f, _ in array)):
        return None
    par = {d: product(array, d, True) for d in "MPQCRS"}
    lane = {d: product(inner, d, True) for d in "CRS"}
    loops = [(d, f) for d, f, axis in (*outer, *array, *inner) if not axis and f > 1]  # outermost first
    lc, kr, ks = (par[d] * lane[d] for d in "CRS")
    # A DSP multiplies two weights by two inputs: channels pair along M, pixels along P and Q.
    dsps = math.ceil(par["M"] / 2) * math.ceil(par["P"] * par["Q"] / 2) * lc * kr * ks
    compute = math.prod(f for _, f in loops) * math.ceil(dsps / (cfg["rows"] * cfg["cols"] * cfg["lanes"] / 4))
    held = list(itertools.takewhile(lambda v: v[0] in "PQB", reversed(loops)))  # innermost loops that leave the weights in place
    weights = par["M"] * lc * kr * ks * math.prod(f for _, f in loops) // math.prod(f for _, f in held)
    tiles = product(outer, "MPQ", False) * (1 if in_bank else product(array, "MPQ", False))
    window, hold, lines, fill = (par["P"] + kr - 1, par["Q"] + ks - 1), 1, 0, 0
    for d, f in reversed(loops):  # inputs stay while output channels stream
        if d != "M":
            break
        hold *= f
    first = next(((d, f) for d, f in reversed(loops) if d != "B"), None)
    if par["Q"] == 1 and math.prod(f for d, f in held if d == "Q") >= l["Q"] and (kr, ks) != (1, 1):  # pixels stream along whole rows
        if par["R"] > 1:  # PEs of one column share the kernel rows, as in rs
            window = (par["P"] + kr - 1, 1)
        else:  # line buffer: only the newest pixel of each row is read, after a start-up of one row
            window, lines, fill = (par["P"], 1), kr - 1, l["Q"] + 1 if kr > 1 else 1
    elif hold > 1:  # read the window over several cycles
        across = math.ceil(window[1] / hold)
        window = (math.ceil(window[0] / max(1, hold // window[1])), across)
    # Loops of the bank level come before those of the PE level in time, so both count towards the depth of a bank.
    depth = product(array, "MPQ", False) * product(inner, "MPQ", False)
    t_weight, t_drain = math.ceil(weights * fm.WEIGHT_BITS / cfg["wbits"] / tiles), math.ceil(fm.outputs(layer) / tiles / fm.drain_units(cfg))
    cycles = tiles * (max(math.ceil(compute / tiles), t_weight, t_drain) + fm.TILE_OVERHEAD + fill) + t_drain
    kinds = {"C": "output", "R": "output", "S": "output", "B": "output", "P": "weight", "Q": "weight", "M": "input"}
    # The nibble loop only repeats a Conv1 step, so the loop outside it tells what stays in place.
    return {"cycles": cycles, "sums": "banks" if in_bank else "PEs", "stationary": kinds[first[0]] if first else "output", "window": window, "lc": lc, "in_bits": 4,
            "line_bits": lines * lc * 4, "banks": par["M"] * par["P"] * par["Q"], "depth": depth, "pe_sum": in_bank and "O" in pe_keeps,
            "text": " | ".join(f"{name} {' '.join(d + str(f) for d, f, axis in part if f > 1 and bool(axis) == spatial) or '-'}"
                               for name, part, spatial in (("array", array, True), ("lanes", inner, True), ("loops", [*outer, *array, *inner], False)))}


def slowdown(cfg, banks):
    """Estimated clock loss from fan-out and feature banks, as in explore.slowdown."""
    fanout, per_bank = (ex.ASSUME[k][1] for k in ("clock_loss_fanout", "clock_loss_banks"))
    return 1 + fanout * max(math.log2(max(cfg["rows"], cfg["cols"]) / 8), 0) + per_bank * max(math.log2(banks / 8), 0)


def network(cfg, layers):
    """Score of an array with one mapping per convolution; FC layers use the mapping of the model."""
    banks = layers["conv1"]["sums"] == "banks"
    depth = max(p["depth"] for p in layers.values())
    fc = {**cfg, "dataflow": "ws" if banks or cfg["cols"] == 1 else "os"}  # os pairs two columns per DSP; one column holds M on the rows
    perfs = {**layers, **{n: fm.layer_perf(fc, n) for n in ("fc1", "fc2")}}
    # Deep banks are block RAM as in ws, shallow ones LUTRAM as in is.
    hw = {**cfg, "mult": "cascade", "dataflow": ("ws" if depth > 64 else "is") if banks else "os", "acc": (max(p["banks"] for p in layers.values()), depth)}
    q = ex.resources(hw, perfs)
    lut = q["lut"] + (22 * cfg["rows"] * cfg["cols"] if any(p["pe_sum"] for p in layers.values()) else 0)
    use = {**{k: 100 * q[k] / fm.DEVICE[k] for k in ex.RESOURCES}, "lut": 100 * lut / fm.DEVICE["lut"]}
    area = max(use[k] / ex.SETTINGS["routable"][k] for k in ex.RESOURCES)
    cycles = sum(p["cycles"] for p in perfs.values())
    energy = sum(p["energy"] for p in layers.values())
    time = cycles * slowdown(cfg, q["feature_banks"])
    return {"score": ex.score(time, energy, area) if area <= 1 else math.inf, "time_area": ex.score(time, 1, area), "cycles": cycles, "area": area, "use": use, "feature_banks": q["feature_banks"], "energy": energy}


def folder(array, layer):
    return OUT / "searches" / "x".join(map(str, array)) / layer


def inputs(array, layer):
    cfg, run = config(array), "conv1_rgb8" if layer == "conv1" else layer
    return {"arch.yaml": ex.free_arch(cfg), "ert.yaml": fa.ert_yaml({**cfg, "dataflow": "ws"}, 4), "prob.yaml": (ex.ROOT / "prob" / f"{run}.yaml").read_text(),
            "constraints.yaml": ex.free_constraints(layer, tuple(array)), "mapper.yaml": MAPPER}


def digest(array, layer):
    return hashlib.sha256(json.dumps([inputs(array, layer), OPEN["minutes"]]).encode()).hexdigest()


def finished(array, layer):
    marker = folder(array, layer) / "done.json"
    return marker.is_file() and json.loads(marker.read_text())["sha256"] == digest(array, layer)


def search(array, layer, build, children):
    """Run Timeloop for the time budget; the log of a stopped search holds every mapping found so far."""
    out = folder(array, layer)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for name, text in inputs(array, layer).items():
        (out / name).write_text(text)
    log = out / "search.log"
    with log.open("w") as handle:
        child = subprocess.Popen([str(build / "timeloop-mapper"), *inputs(array, layer)], cwd=out, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True,
                                 env={"LD_LIBRARY_PATH": f"{build}:{build.parent / 'lib'}"})
        children.append(child)
        try:
            child.wait(60 * OPEN["minutes"])
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        else:
            return f"stopped early, see {log}"
    lines = dict.fromkeys(line[line.index("Util"):] for line in log.read_text().split("\n")[:-1] if "pJ/Compute" in line and "L0[" in line)  # complete, unique
    (out / "mappings.txt").write_text("\n".join(lines) + "\n")
    log.unlink()
    (out / "done.json").write_text(json.dumps({"sha256": digest(array, layer), "mappings": len(lines)}) + "\n")
    return f"{len(lines)} different mappings"


def candidates(cfg, layer, lines):
    """Buildable mappings by the place of the sums: the fastest for every distinct hardware need, best first."""
    best = {"PEs": {}, "banks": {}}
    for line in lines:
        levels, pj = parse(line)
        if p := analyse(cfg, layer, levels):
            p["energy"] = pj * fm.operations(cfg, layer)
            p["layer_score"] = p["cycles"] * p["energy"] ** ex.SETTINGS["objective"]["energy"]
            need = tuple(p[k] for k in ("window", "lc", "line_bits", "banks", "depth", "pe_sum"))
            if need not in best[p["sums"]] or p["layer_score"] < best[p["sums"]][need]["layer_score"]:
                best[p["sums"]][need] = p
    return {kind: sorted(found.values(), key=lambda p: p["layer_score"])[:KEEP] for kind, found in best.items()}


def rank(array):
    """Best design with sums in the PEs and best with sums in banks, over drain widths and combinations of layer mappings."""
    lines = {n: (folder(array, n) / "mappings.txt").read_text().splitlines() for n in ex.CONVS}
    best = {}
    for drain in ex.SPACE["drain"]:
        cfg = {**config(array), "drain": drain}
        found = {n: candidates(cfg, n, lines[n]) for n in ex.CONVS}
        for kind in ("PEs", "banks"):
            for choice in itertools.product(*(found[n][kind] for n in ex.CONVS)):
                layers = dict(zip(ex.CONVS, choice, strict=True))
                r = network(cfg, layers)
                if r["score"] < best.get(kind, {"score": math.inf})["score"]:
                    best[kind] = {**r, "array": array, "sums": kind, "drain": drain, "layers": layers}
    return list(best.values()), {n: len(v) for n, v in lines.items()}


def fixed(array):
    """Best design of the four fixed dataflows on this array by the model of explore.py, with the same port and options."""
    best = None
    for df, drain in itertools.product(ex.SPACE["dataflow"], ex.SPACE["drain"]):
        cfg = {**config(array), "dataflow": df, "drain": drain}
        if (df == "rs" and cfg["rows"] < 3) or not fm.valid_primary(cfg):
            continue
        r = fm.evaluate(cfg)
        q = ex.resources({**cfg, "mult": "cascade"}, r["perfs"])
        area = max(100 * q[k] / fm.DEVICE[k] / ex.SETTINGS["routable"][k] for k in ex.RESOURCES)
        value = ex.score(r["cycles"] * slowdown(cfg, q["feature_banks"]), 1, area)  # without energy, which Timeloop counts differently
        if area <= 1 and (best is None or value < best[0]):
            best = value, df, r["cycles"], area
    return best


def report():
    ready = [a for a in OPEN["arrays"] if all(finished(a, n) for n in ex.CONVS)]
    if not ready:
        sys.exit("no array has all three searches finished")
    ranked = {tuple(a): rank(a) for a in ready}
    designs = sorted((d for found, _ in ranked.values() for d in found), key=lambda d: d["score"])
    name = lambda a: "x".join(map(str, a))
    known = {tuple(a): fixed(a) for a in ready}
    reference = min((v[0], name(a), v[1]) for a, v in known.items() if v)
    w = ex.SETTINGS["objective"]
    out = ["# Open-dataflow search", "", f"Generated by `timeloop/scripts/open_search.py`: {OPEN['minutes']} minutes per array and layer, {len(ready)} of {len(OPEN['arrays'])} arrays finished.", "",
           (f"Timeloop sampled mappings without a dataflow. Buildable ones are ranked by time^{w['latency']:g} x energy^{w['energy']:g} x area^{w['area']:g}; area is the use of the "
            "scarcest FPGA resource against AMD's guideline. Resources, clock loss and energy are model estimates."), "", "## Ranking", "",
           (f"`Against fixed`: time and area only, against the best fixed-dataflow design of these arrays ({reference[2]} {reference[1]}); below 0% the open mapping is better. "
            "An array whose open mapping needs more cycles than its fixed dataflow was not searched long enough: raise `minutes`."), "",
           *ex.table(["Array", "Partial sums in", "Stationary in Conv1 / 2 / 3", "Cycles", "LUT %", "DSP %", "BRAM %", "Feature banks", "Worse score", "Against fixed", "Best fixed dataflow", "Its cycles"],
                     [[name(d["array"]), d["sums"], " / ".join(p["stationary"] for p in d["layers"].values()), d["cycles"], *(round(d["use"][k], 1) for k in ("lut", "dsp", "bram36")),
                       d["feature_banks"], f"{100 * (d['score'] / designs[0]['score'] - 1):.0f}%", f"{100 * (d['time_area'] / reference[0] - 1):+.0f}%",
                       *(known[tuple(d["array"])] or (0, "none", ""))[1:3]] for d in designs]),
           "## Winning mappings", "", "`array`: loops across PEs; `lanes`: inside a PE; `loops`: in time, outermost first.", ""]
    for d in designs[:3]:
        out += [f"### {name(d['array'])}, partial sums in {d['sums']}, drain {d['drain']}", "",
                *ex.table(["Layer", "Cycles", "Stationary", "Mapping"], [[n, p["cycles"], p["stationary"], p["text"].replace("|", ";")] for n, p in d["layers"].items()])]
    out += ["## Search effort", "", *ex.table(["Array", *(f"{n}, different mappings" for n in ex.CONVS)], [[name(a), *n.values()] for a, (_, n) in ranked.items()])]
    (OUT / "report.md").write_text("\n".join(out) + "\n")
    print(f"best: {name(designs[0]['array'])}, sums in {designs[0]['sums']}, {designs[0]['cycles']} cycles; wrote {OUT / 'report.md'}")


def main():
    fm.TILE_OVERHEAD, fm.FLEXIBLE_ROWS = ex.ASSUME["cycles_per_tile"][1], True
    for rows, cols, lanes in OPEN["arrays"]:
        if rows * cols * lanes / 4 > fm.DEVICE["dsp"]:
            sys.exit(f"{rows}x{cols}x{lanes} needs more DSPs than the device has")
    if sys.argv[1:] != ["report"]:
        todo = [(a, n) for a in OPEN["arrays"] for n in ex.CONVS if not finished(a, n)]
        print(f"{len(todo)} searches, about {math.ceil(len(todo) / OPEN['parallel']) * OPEN['minutes']:.0f} minutes", flush=True)
        build, children, start = run_m2.find_build(), [], time.monotonic()
        pool = ThreadPoolExecutor(OPEN["parallel"])
        jobs = {pool.submit(search, a, n, build, children): (a, n) for a, n in todo}
        try:
            for job, (a, n) in jobs.items():
                print(f"[{(time.monotonic() - start) / 60:.0f} min] {a} {n}: {job.result()}", flush=True)
        except KeyboardInterrupt:
            pool.shutdown(wait=False, cancel_futures=True)
            for child in children:
                child.kill()
            sys.exit("interrupted; run the same command to resume")
    report()


if __name__ == "__main__":
    main()
