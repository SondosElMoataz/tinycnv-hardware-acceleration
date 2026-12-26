#!/usr/bin/env python3
"""Compare the shared accelerators of experiments/synthesis/shared/plans.py: schedules, latency, utilization, energy proxy, resources.

Writes results/timeloop/open/shared_design.md. Latency comes from the RTL simulation (experiments/synthesis/run.py simulate); resources are
estimates from the generated tables with the unit costs of fpga_model.py, plus what the search left out: operand multiplexers, lane skew,
window registers and result buffers."""

import csv
import math
import sys
from collections import Counter
from pathlib import Path

import explore as ex
import fpga_model as fm
import open_search

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/synthesis/shared"))
import plans

OUT = ROOT / "results/timeloop/open/shared_design.md"
MAIN = ("32x8x27_open", "48x8x12_open", "16x8x36_open")


def simulated():
    """Cycles per layer of every plan whose simulation passed."""
    rows = csv.reader((ROOT / "results/synthesis/simulation.csv").open())
    return {label.removeprefix("shared_array_"): list(map(int, result.split("=")[1].split("/")))
            for label, _, result in rows if label.startswith("shared_array_") and result.startswith("PASS cycles=")}


def mux_luts(inputs):
    """LUT6 per bit of an n:1 multiplexer; two 2:1 multiplexers with one select share a LUT."""
    return {0: 0, 1: 0, 2: 0.5, 3: 1, 4: 1}[inputs]


def resources(d):
    """LUTs by block, FFs, block RAM and DSPs. Estimates."""
    pes, bank_bits = 4 * d.cells, 4 * d.channels
    address, rotation = max(1, (d.depth - 1).bit_length()), 3  # LUTs per bit of six 2:1 stages with a register in between
    operands = d.cells * 2 * d.lanes
    chains = math.ceil(d.lanes / d.plan["chain"])
    unpack = chains * 11 + (chains - 1) * 13
    lut = {"cells": pes * unpack}
    ff = pes * (chains - 1) * 12
    slots = 2 * d.plan["slots"]
    store = lambda depth: 18 * (1 if depth <= 2 else 11 / 18) + 18  # LUTRAM (14 bits per 8 LUTs, 32 deep) and adder
    if d.banked:
        clusters = d.cells // 12
        lut["partial sums"] = clusters * 4 * (4 * 2 * 14 + 3 * 16 + store(slots) + 3 * store(2) + 16)
        ff += clusters * 4 * (4 * 4 * 14 + 3 * 16)
    else:
        lut["partial sums"] = pes * (store(slots) + 4)
        ff += pes * 18
    lut["result select"] = len(d.ports()) * 9
    lut["input multiplexers"] = sum(4 * mux_luts(len(set(filter(None, s)))) for s in d.operands)
    lut["weight skew and select"] = sum(4 for s, _ in d.positions if s > 1)
    ff += 8 * len(d.positions) + 18 * len(d.ports())
    if d.banked:
        lut["weight skew and select"] += sum(2 for k, spot in d.weight_of[0].items() if d.weight_of[1][k] not in (None, spot))
        ff += 4 * operands
    lut["input memory"] = d.banks * (address * (2 + rotation) + bank_bits * rotation)
    ff += d.banks * (3 * address + 3 * bank_bits) + 4 * len(d.operands) + 4 * sum(d.history.values()) + 8 * len(d.history)
    lut["control"] = 1500  # as in fpga_model
    ff += 1500
    # Threshold and pooling unit behind every result port, with the thresholds of the channels that it meets.
    channels = Counter()
    for layer in d.layers[:4]:
        met = [set() for _ in d.ports()]
        for line in d.outputs(layer):
            for port, spot in enumerate(line):
                if spot:
                    met[port].add(spot[0])
        for port, found in enumerate(met):
            channels[port] += len(found)
    lut["thresholds and pooling"] = sum(math.ceil(15 * fm.THRESHOLD_BITS / 2) * math.ceil(n / 32) + 15 * 10 + 10 + 16 for n in channels.values())
    ff += 40 * len(channels)
    bram = d.banks * math.ceil(bank_bits / 36) * math.ceil(d.depth / 512) / 2 + math.ceil(d.port / 72)
    return {"parts": lut, "lut": sum(lut.values()), "ff": ff, "bram36": bram, "dsp": d.cells * d.lanes}


def energy(d):
    """Relative units per layer by the coefficients of fpga_model: words that the memories really read, operand moves, additions, sums."""
    out = []
    for mode, layer in enumerate(d.layers):
        name, active = layer.name, sum(isinstance(v, tuple) for row in layer.where for v in row)  # DSPs in use
        pixels = 2 if name.startswith("conv") else 1
        steps = layer.compute
        held = math.prod(n for n in [1, *(n for d_, n, _ in _innermost(layer, "PQB"))])
        words = 8 if d.loads_once(layer) else steps // held
        weights = words * sum(isinstance(w.get(mode), tuple) for _, w in d.positions)
        windows = steps // layer.hold
        inputs = windows * len(layer.place) * layer.word
        operations = fm.operations({"conv1": "nibble"}, name)
        updates = operations / (active / sum(any(isinstance(v, tuple) for v in row) for row in layer.where))
        adds = (operations - updates) * fm.e_add(10) + updates * fm.e_add(18)
        store = fm.e_small(18, 2 * d.plan["slots"])
        if d.banked:
            groups = 32 if name == "conv1" else 8  # cells that end in one bank: 3 or 12
            psum = updates * 18 * fm.E_BIT_HOP + steps * groups * 4 * (2 * store + fm.e_add(18))
        else:
            psum = 2 * updates * store
        moves = active * (2 * (1 if d.loads_once(layer) else words) + pixels * windows) * 4 * fm.E_BIT_HOP
        results = fm.outputs(name) * (store + (15 * fm.e_add(18) if name != "fc2" else 0) + 4 * 18 * fm.E_BIT_HOP) + fm.stored_outputs(name) * fm.e_bram(4)
        out.append(operations * fm.e_mult(4) + adds + (weights + inputs) * fm.e_bram(4) + psum + moves + results)
    return out


def _innermost(layer, dims):
    for step in reversed(layer.steps):
        if step[0] not in dims:
            return
        yield step


def describe(spec):
    text = lambda v: " ".join(f"{d}{n}" for d, n in v if n > 1 and d != "D") or "-"
    return text(spec["cells"]), text(spec["lanes"]) if "spread" not in spec else f"C{spec['spread'] * 4} (whole cluster)", text(spec["loops"])


def stationary(d, layer):
    if d.loads_once(layer):
        return "weights"
    inner = [v for v in layer.steps if v[0] != "B"]
    return {"M": "inputs", "P": "weights", "Q": "weights"}.get(inner[-1][0], "sums") if inner else "sums"


def compare(cycles):
    rows = {}
    for name in cycles:
        d = plans.Design(name)
        q, e = resources(d), energy(d)
        use = {k: 100 * q[k] / fm.DEVICE[k] for k in ex.RESOURCES}
        area = max(use[k] / ex.SETTINGS["routable"][k] for k in ex.RESOURCES)
        r, c, lanes = d.plan["array"]
        time = sum(cycles[name]) * open_search.slowdown({"rows": r, "cols": c}, d.banks)
        rows[name] = {"design": d, "q": q, "energy": e, "use": use, "area": area, "cycles": cycles[name], "total": sum(cycles[name]), "score": ex.score(time, sum(e), area), "mult": r * c * lanes}
    return rows


def report(rows):
    best, base = min(v["score"] for v in rows.values()), sum(rows["16x8x36_fixed"]["energy"])
    out = ["# Shared designs for the selected mappings", "",
           ("Generated by `timeloop/scripts/shared_design.py` from `experiments/synthesis/shared/plans.py`. `_open`: mappings of the open-dataflow search; `_fixed`: the output-stationary "
            "mappings of the exploration, for reference. **Cycles are simulated** on RTL that runs all five layers of the trained network, start to last partial sum, and matches every golden "
            "sum; thresholds, pooling, write-back and host I/O are not in the RTL. **Resources, energy and clock loss are estimates.**"), "", "## Comparison", "",
           *ex.table(["Design", "Cycles", "Logical MAC utilization", "Energy proxy", "LUT %", "FF %", "BRAM %", "DSP %", "Share of guideline", "Input banks", "Score"],
                     [[n, v["total"], f"{100 * fm.TOTAL_MACS / v['total'] / v['mult']:.0f}%", round(sum(v["energy"]) / base, 2), *(round(v["use"][k], 1) for k in ex.RESOURCES), f"{100 * v['area']:.0f}%",
                       v["design"].banks, f"+{100 * (v['score'] / best - 1):.0f}%"] for n, v in rows.items()]),
           ("Utilization is useful MACs / (cycles x multipliers); Conv1 needs two 4-bit passes, so it cannot exceed 50% there. Energy is relative to 16x8x36_fixed. "
            "Score is the project objective (time x energy^0.25 x area^0.5, with the assumed clock loss), as distance to the best row."), "",
           "## LUT estimate by block", "", *ex.table(["Block", *rows], [[part, *(round(v["q"]["parts"].get(part, 0)) for v in rows.values())] for part in
                                                                  ("cells", "partial sums", "input multiplexers", "input memory", "weight skew and select", "result select", "control", "thresholds and pooling")]
                                                    + [["total", *(round(v["q"]["lut"]) for v in rows.values())]]),
           "## Shared hardware", "",
           *ex.table(["Design", "Distinct input operands", "Most sources per operand", "Reads per window (Conv1/2/3)", "Weight port, bits", "Weight words", "Window and skew registers, bits", "Writes / steps of the busiest bank (Conv1/2/3)"],
                     [[n, len(v["design"].operands), max(len(set(filter(None, s))) for s in v["design"].operands), " / ".join(str(len(l.chunks)) for l in v["design"].layers[:3]), v["design"].port, v["design"].wbase[-1],
                       4 * (sum(v["design"].history.values()) + 2 * len(v["design"].history)), ", ".join(f"{a}/{b}" for a, b in v["design"].write_back().values())] for n, v in rows.items()]),
           "## Schedules", "", ("`cells` and `lanes` are loops in space: M counts pairs of output channels and the paired pixel dimension pairs of pixels, because one DSP multiplies two weights by two inputs. "
                                "`loops` run in time, outermost first. `Held` is what the innermost loop keeps in place."), ""]
    for n, v in rows.items():
        d = v["design"]
        out += [f"### {n}", "", f"{d.plan['source'].capitalize()}. Partial sums in {'banks outside the cells' if d.banked else 'the PEs'}.", "",
                *ex.table(["Layer", "Cells", "Lanes", "Loops", "Held", "Sums per accumulator", "Compute steps", "Cycles", "MAC utilization", "Energy share"],
                          [[layer.name, *describe(layer.spec), stationary(d, layer), layer.slots, layer.compute, c, f"{100 * fm.macs(layer.name) / c / v['mult']:.0f}%", f"{100 * e / sum(v['energy']):.0f}%"]
                           for layer, c, e in zip(d.layers, v["cycles"], v["energy"], strict=True)])]
    return "\n".join(out)


def main():
    cycles = simulated()
    if missing := [n for n in plans.PLANS if n not in cycles]:
        sys.exit(f"no passing simulation of {', '.join(missing)}: run experiments/synthesis/run.py simulate --only '^S_'")
    OUT.write_text(report(compare({n: cycles[n] for n in (*MAIN, *(p for p in plans.PLANS if p not in MAIN))})).rstrip() + "\n")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
