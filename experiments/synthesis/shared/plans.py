#!/usr/bin/env python3
"""Layer schedules of one shared accelerator per architecture, and everything the hardware needs to run them. Standard library only.

  plans.py list
  plans.py rtl <plan> <out_dir>                 plan_pkg.sv and routes.sv for rtl/
  plans.py vectors <plan> <out_dir> [--image N] memory contents and expected sums of all five layers

A DSP multiplies two weights (output channels m, m+1) by two inputs (a pixel pair), so the unit of an array is a cell of four PEs:
`lanes` DSPs that add in the cascade and give four sums. A plan states for every layer

  cells   loops across cells, major first; M and the paired pixel dimension count pairs, D repeats a cell that is not needed
  lanes   loops across the lanes of a cell, major first
  loops   loops in time, outermost first; `tile` is the number of outer loops that select a tile of output sums

and the rest is derived: feature layout and bank offsets, operand sources, weight words, loop deltas and the order of the results."""

import argparse
import itertools
import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ARTIFACTS = Path(__file__).resolve().parents[3] / "artifacts/seed42-v1/hw"
LAYERS = {  # M, C, P, Q, kernel; order of the hardware modes
    "conv1": (16, 3, 32, 32, 3), "conv2": (32, 16, 16, 16, 3), "conv3": (64, 32, 8, 8, 3), "fc1": (64, 1024, 1, 1, 1), "fc2": (10, 64, 1, 1, 1)}
NAMES = tuple(LAYERS)
LEVELS = 6  # loops of the nest hardware
REDUCED = "CRSB"
ZERO = "zero"  # an operand that must multiply by zero, as opposed to None: its result is not used
WEIGHT_PORT = 4096  # bits per cycle, the limit used by the search


def loops(text):
    """'P4 C2' -> [('P', 4), ('C', 2)]"""
    return [(t[0], int(t[1:])) for t in text.split()]


def L(cells, lanes, time, tile, pair="Q", word=None, **extra):
    return {"cells": loops(cells), "lanes": loops(lanes), "loops": loops(time), "tile": tile, "pair": pair, "word": word, **extra}


# `banks` words of `channels` 4-bit codes are read per cycle. `chain`: lanes per DSP cascade. `slots`: partial sums per tile and accumulator.
PLANS = {
    "32x8x27_open": {
        "array": (32, 8, 27), "banks": 24, "channels": 8, "chain": 9, "slots": 8, "banked": False, "source": "selected by the open search",
        "conv1": L("P8 Q8", "R3 S3 C3", "Q2 P4 B2 M8", 2, word=3),
        "conv2": L("M4 P4 Q4", "R3 C8", "P4 C2 S3 Q2 M4", 1),
        "conv3": L("M8 P2 Q4", "S3 C8", "M2 P4 C4 R3 M2", 2),
        "fc1": L("M16 D4", "C24", "M2 C43", 1), "fc2": L("M16 D4", "C24", "C3", 0)},
    "16x8x36_open": {
        "array": (16, 8, 36), "banks": 18, "channels": 4, "chain": 9, "slots": 8, "banked": False, "source": "selected by the open search",
        "conv1": L("M2 P16", "R3 S3 C4", "P2 Q8 B2 Q2 M4", 2, word=4),
        "conv2": L("M2 P4 Q4", "R3 S3 C4", "P2 Q2 P2 C4 M8", 3),
        "conv3": L("M4 P4 Q2", "R3 S3 C4", "Q2 M2 P2 C8 M4", 3),
        "fc1": L("M16 D2", "C28", "M2 C37", 1), "fc2": L("M16 D2", "C28", "C3", 0)},
    # Sums of three cells (kernel rows) or twelve cells (kernel rows and channels) go to banks. Conv1 keeps the weights of all 16 channels
    # in the cells and forms the kernel columns by delaying the pixel columns (`columns`), so two extra columns start each sweep.
    "48x8x12_open": {
        "array": (48, 8, 12), "banks": 16, "channels": 4, "chain": 6, "slots": 16, "banked": True, "source": "selected by the open search; loop order of Conv1 and Conv3 changed",
        "conv1": L("M8 P4 R3", "S3 C4", "P4 Q34 B2", 2, pair="P", columns=2),
        "conv2": L("P4 Q2 C4 R3", "S3 C4", "P4 Q4 M16", 2),
        "conv3": L("P8 C4 R3", "S3 C4", "M2 Q4 C2 M16", 2),
        "fc1": L("M8 D12", "", "M4 C16", 1, spread=16), "fc2": L("M8 D12", "", "", 0, spread=16)},
    "32x8x27_fixed": {
        "array": (32, 8, 27), "banks": 40, "channels": 8, "chain": 9, "slots": 8, "banked": False, "source": "output stationary, as pinned in the exploration",
        "conv1": L("M8 P2 Q4", "R3 S3 C3", "P8 B2 P2 Q4", 1, word=3),
        "conv2": L("M16 Q4", "R3 C8", "P4 C2 S3 P4 Q2", 1),
        "conv3": L("M16 Q4", "R3 S3 C3", "M2 C11 P8", 1, word=3),
        "fc1": L("M16 D4", "C24", "M2 C43", 1), "fc2": L("M16 D4", "C24", "C3", 0)},
    "16x8x36_fixed": {
        "array": (16, 8, 36), "banks": 30, "channels": 4, "chain": 9, "slots": 8, "banked": False, "source": "output stationary, as pinned in the exploration",
        "conv1": L("M8 Q4", "R3 S3 C4", "P16 B2 P2 Q4", 1, word=4),
        "conv2": L("M8 Q4", "R3 S3 C4", "M2 P4 C4 P4 Q2", 2),
        "conv3": L("M8 Q4", "R3 S3 C4", "M4 C8 P8", 1),
        "fc1": L("M16 D2", "C28", "M2 C37", 1), "fc2": L("M16 D2", "C28", "C3", 0)},
}


@dataclass
class Layer:
    """One schedule, resolved to operands, feature layout and loop steps."""
    name: str
    spec: dict
    size: dict
    word: int  # channels per feature word
    where: list  # [cell][lane] -> None | ZERO | (m pair base, p, q, c, r, s) of the first multiplier
    steps: list  # (dimension, count, step), outermost first
    inside: dict  # iterations of a dimension covered in space
    strides: dict = field(default_factory=dict)
    chunks: list = field(default_factory=list)  # [chunk][k] -> word offset // banks, or None
    place: dict = field(default_factory=dict)  # (dp, dq, channel word) -> (chunk, k)
    base: int = 0
    words: int = 0

    @property
    def hold(self):
        """Innermost iterations that keep the input window."""
        return math.prod(n for _, n, _ in itertools.takewhile(lambda v: v[0] == "M", reversed(self.steps)))

    @property
    def tile_steps(self):
        return math.prod(n for _, n, _ in self.steps[self.spec["tile"]:])

    @property
    def compute(self):
        return math.prod(n for _, n, _ in self.steps)

    @property
    def slots(self):
        return math.prod(n for d, n, _ in self.steps[self.spec["tile"]:] if d not in REDUCED)

    def paired(self, m_or_x):
        return self.spec["pair"] == m_or_x


def digits(index, spec):
    """Mixed-radix digits of an index, major first, or None beyond the last value."""
    out = []
    for d, n in reversed(spec):
        index, digit = divmod(index, n)
        out.append((d, digit))
    return None if index else out


def resolve(plan, name):
    spec = plan[name]
    m, c, p, q, k = LAYERS[name]
    size = {"M": m, "C": c, "P": p, "Q": q, "R": k, "S": k, "B": 2 if name == "conv1" else 1}
    cells, lanes = plan["array"][0] * plan["array"][1] // 4, plan["array"][2]
    lane_c = dict(spec["lanes"]).get("C", 1)
    inside = {d: 1 for d in "MPQCRSB"}
    for d, n in spec["cells"] + spec["lanes"]:
        if d != "D":
            inside[d] *= n
    inside["M"] *= 2
    if name.startswith("conv"):
        inside[spec["pair"]] *= 2
    if "spread" in spec:
        inside["C"] = spec["spread"] * plan["channels"]
    where = []
    for cell in range(cells):
        at = digits(cell, spec["cells"])
        repeat = at is None or ("spread" not in spec and any(d == "D" and v for d, v in at))
        at = dict(at or [])
        row = []
        for lane in range(lanes):
            v = {"M": 2 * at.get("M", 0), "P": at.get("P", 0), "Q": at.get("Q", 0), "C": at.get("C", 0) * lane_c, "R": at.get("R", 0), "S": 0}
            if name.startswith("conv"):
                v[spec["pair"]] *= 2
            if repeat:
                row.append(None)
                continue
            if "spread" in spec:  # channel words fill the first word of every cell, then the second ones
                words = lanes // plan["channels"]
                word = lane // plan["channels"] * len(range(cells // 8)) + at["D"]
                v["C"] = word * plan["channels"] + lane % plan["channels"]
                used = word < spec["spread"] and words
            else:
                inner = digits(lane, spec["lanes"])
                used = inner is not None
                for d, n in inner or []:
                    v[d] += n
            used = used and not (v["C"] >= size["C"])
            row.append(tuple(v[d] for d in "MPQCRS") if used else ZERO)
        where.append(row)
    steps, done = [], dict(inside)
    for d, n in reversed(spec["loops"]):
        steps.append((d, n, done[d]))
        done[d] *= n
    columns = spec.get("columns", 0)
    for d in "MPQCRSB":
        assert done[d] - (columns if d == "Q" else 0) >= size[d], (name, d, done[d], size[d])
    return Layer(name, spec, size, spec["word"] or plan["channels"], where, steps[::-1], inside)


def window_words(layer):
    """Feature words (row, column, channel word) that one input window needs, relative to its corner."""
    out = set()
    x = {"P": 1, "Q": 1}
    if layer.name.startswith("conv"):
        x[layer.spec["pair"]] = 2
    for row in layer.where:
        for v in row:
            if isinstance(v, tuple):
                _, p, q, c, r, s = v
                s = 0 if "columns" in layer.spec else s
                out |= {(p + i + r, q + j + s, c // layer.word) for i in range(x["P"]) for j in range(x["Q"])}
    return sorted(out)


def lay_out(layer, banks, writable=lambda strides: True):
    """Smallest layout in which any window is read in `hold` cycles and `writable` holds: a word lives in bank (linear address mod banks).

    The feature map is stored with its zero border, so the hardware needs no border logic."""
    words, pad = window_words(layer), 2 if layer.name.startswith("conv") else 0
    size = {"P": layer.size["P"] + pad, "Q": layer.size["Q"] + pad, "C": math.ceil(layer.size["C"] / layer.word), "B": layer.size["B"]}
    if "columns" not in layer.spec:
        size["P"] = max(size["P"], 1)
    best = None
    for order in itertools.permutations([d for d in "PQC" if size[d] > 1] or ["C"]):
        for gaps in itertools.product(range(banks), repeat=max(0, len(order) - 1)):
            strides, stride = {}, 1
            for d, gap in zip(order, (*gaps, 0), strict=True):
                strides[d] = stride
                stride = stride * size[d] + gap
            total = stride * size["B"]
            if best and total >= best[0]:
                continue
            offsets = [dp * strides.get("P", 0) + dq * strides.get("Q", 0) + dc * strides.get("C", 0) for dp, dq, dc in words]
            strides = {**{d: 0 for d in "PQC"}, **strides, "B": stride}
            if max(Counter(o % banks for o in offsets).values()) <= layer.hold and writable(strides):
                best = total, strides, offsets
    if best is None:
        raise SystemExit(f"{layer.name}: no layout of {len(words)} words per window in {banks} banks and {layer.hold} cycles")
    layer.words, layer.strides, offsets = best
    by_bank = {}
    for word, offset in sorted(zip(words, offsets, strict=True), key=lambda v: v[1]):
        by_bank.setdefault(offset % banks, []).append((word, offset // banks))
    count = max(map(len, by_bank.values()))
    layer.chunks = [[None] * banks for _ in range(count)]
    for k, entries in by_bank.items():
        for chunk, (word, high) in enumerate(entries):
            layer.chunks[chunk][k] = high
            layer.place[word] = (chunk, k)


def skew(lane, lanes, chain):
    """Delay of a lane in the DSP cascade; the same rule as skew.sv."""
    longest, length = min(lanes, chain), min(lanes - lane // chain * chain, chain)
    return lane % chain + longest - length


def tile_time(layer):
    """Steps in which the pooled results of a tile are stored; with one column per tile, every second tile completes a pooling group."""
    return layer.tile_steps * (2 if "columns" in layer.spec else 1)


def pooled_outputs(design, layer):
    """Per tile the pooled outputs (m, p, q) that become complete."""
    lines, size = list(design.outputs(layer)), layer.slots * design.share(layer)
    return [{(m, p // 2, q // 2) for line in lines[at:at + size] for m, p, q in filter(None, line) if p % 2 and q % 2} for at in range(0, len(lines), size)]


def write_load(banks, layer, strides, pooled):
    """Most writes that one bank takes for a tile when the previous layer stores its results in this layout.

    A write covers a pair of channels (one byte lane). This is a load, not a schedule: it assumes a small queue per bank."""
    worst = 0
    for tile in pooled:
        load = Counter()
        for m, p, q in tile:
            if m % 2 == 0:
                word = m // layer.word
                at = (word * 16 + p * 4 + q) * strides["C"] if layer.name == "fc1" else (p + 1) * strides["P"] + (q + 1) * strides["Q"] + word * strides["C"]
                load[at % banks] += 1
        worst = max(worst, max(load.values(), default=0))
    return worst


class Design:
    """All hardware tables of one plan."""

    def __init__(self, name):
        self.name, self.plan = name, PLANS[name]
        rows, cols, self.lanes = self.plan["array"]
        self.cells, self.banks, self.channels, self.banked = rows * cols // 4, self.plan["banks"], self.plan["channels"], self.plan["banked"]
        self.layers = [resolve(self.plan, n) for n in NAMES]
        base = 0
        for before, layer in zip([None, *self.layers[:-1]], self.layers, strict=True):
            stored = before and before.name.startswith("conv")
            pooled = pooled_outputs(self, before) if stored else []

            def writable(strides, before=before, layer=layer, pooled=pooled):
                return not pooled or (write_load(self.banks, layer, strides, pooled) <= tile_time(before) and self.accepts(layer, strides))

            lay_out(layer, self.banks, writable)
            assert layer.slots <= self.plan["slots"] and len(layer.steps) <= LEVELS and layer.word <= self.channels
            layer.base = base
            base += math.ceil(layer.words / self.banks) * self.banks + self.banks
        self.depth = math.ceil(base / self.banks)
        self.chunks = max(len(l.chunks) for l in self.layers)
        self.skews = [skew(l, self.lanes, self.plan["chain"]) for l in range(self.lanes)]
        self.route_inputs()
        self.route_weights()
        self.wbase = [0]
        for layer in self.layers:
            self.wbase.append(self.wbase[-1] + self.weight_words(layer))

    def accepts(self, layer, strides):
        """Further condition on the layout of a layer that is written by the one before it; for designs with a write-back unit."""
        return True

    # --- Inputs ---------------------------------------------------------------------------------------
    def route_inputs(self):
        """Sources (window register, delay) of every input operand per mode; operands with equal sources share a register."""
        self.operands, self.input_of = {}, {}
        for cell, x, lane in itertools.product(range(self.cells), range(2), range(self.lanes)):
            sources = []
            for layer in self.layers[:4]:  # both FC layers use the same registers
                v = layer.where[cell][lane]
                if not isinstance(v, tuple) or (x and not layer.name.startswith("conv")):
                    sources.append(None)
                    continue
                _, p, q, c, r, s = v
                if layer.name.startswith("conv"):
                    p, q = p + x * layer.paired("P"), q + x * layer.paired("Q")
                delay = self.skews[lane]
                if "columns" in layer.spec:
                    s, delay = 0, delay + layer.size["B"] * (layer.spec["columns"] - s)
                chunk, k = layer.place[p + r, q + s, c // layer.word]
                sources.append(((chunk * self.banks + k) * self.channels + c % layer.word, delay))
            self.input_of[cell, x, lane] = self.operands.setdefault(tuple(sources), len(self.operands))
        self.history = {}  # window register -> longest delay needed
        for sources in self.operands:
            for value, delay in filter(None, sources):
                self.history[value] = max(delay, self.history.get(value, 0))

    # --- Weights --------------------------------------------------------------------------------------
    def weight_id(self, layer, cell, pair, lane):
        v = layer.where[cell][lane]
        if not isinstance(v, tuple):
            return v
        m = pair if self.loads_once(layer) else v[0] + pair
        return (m, *v[3:])

    def loads_once(self, layer):
        """Conv1 of the banked design: clusters load their weights one after the other and keep them."""
        return self.banked and layer.name == "conv1"

    def route_weights(self):
        """Bits of the weight word for every weight operand. Operands that agree in all modes share one position; words repeat weights where
        a mode shares them more widely, so no multiplexer is needed unless a design would exceed the port (banked: FC has its own source)."""
        self.positions = []  # (skew, {mode: weight})
        index = {}
        groups = [(0, 1, 2), (3, 4)] if self.banked else [(0, 1, 2, 3, 4)]
        self.weight_of = [{} for _ in groups]
        for g, modes in enumerate(groups):
            for cell, pair, lane in itertools.product(range(self.cells), range(2), range(self.lanes)):
                want = {m: self.weight_id(self.layers[m], cell, pair, lane) for m in modes}
                want = {m: w for m, w in want.items() if w is not None}
                if g and all(w == ZERO for w in want.values()):
                    self.weight_of[g][cell, pair, lane] = None  # cleared register
                    continue
                key = (self.skews[lane], g, tuple(want.items()))
                if key not in index:
                    spot = next((i for i, (s, have) in enumerate(self.positions)
                                 if s == self.skews[lane] and all(have.get(m, w) == w for m, w in want.items())), None)
                    if spot is None:
                        spot = len(self.positions)
                        self.positions.append((self.skews[lane], {}))
                    self.positions[spot][1].update(want)
                    index[key] = spot
                self.weight_of[g][cell, pair, lane] = index[key]
        self.port = 4 * len(self.positions)

    def write_back(self):
        """(writes of the busiest bank per tile, steps available) for every convolution."""
        return {a.name: (write_load(self.banks, b, b.strides, pooled_outputs(self, a)), tile_time(a)) for a, b in zip(self.layers[:3], self.layers[1:4], strict=True)}

    def weight_words(self, layer):
        return 8 if self.loads_once(layer) else math.prod(n for d, n, _ in layer.steps if d in "MCRS")

    # --- Loop tables ----------------------------------------------------------------------------------
    def deltas(self, layer, value):
        """Change of a linear quantity when a loop advances and all loops inside it restart, innermost loop first."""
        out, inner = [], 0
        for d, n, step in reversed(layer.steps):
            out.append(value(d, step) - inner)
            inner += (n - 1) * value(d, step)
        return out + [0] * (LEVELS - len(out))

    def tables(self):
        """Contents of plan_pkg: per mode and loop level (0 = innermost)."""
        t = {k: [] for k in ("BOUND", "D_HIGH", "D_LOW", "D_WEIGHT", "D_SLOT", "REDUCES", "IN_TILE", "HOLDS", "NIBBLE", "SKIP", "BASE", "W_BASE", "HOLD", "CHUNKS_USED", "TILE_SLOTS",
                             "SHARE", "OFFSET")}
        for mode, layer in enumerate(self.layers):
            inner = layer.steps[::-1]
            fill = [0] * (LEVELS - len(inner))
            inside = len(inner) - layer.spec["tile"]
            held = len(list(itertools.takewhile(lambda v: v[0] == "M", inner)))
            s = layer.strides
            step = {"P": s["P"], "Q": s["Q"], "R": s["P"], "S": s["Q"], "B": -s["B"], "M": 0}  # B counts down: high nibble first
            address = self.deltas(layer, lambda d, n, step=step, s=s, layer=layer: n // layer.word * s["C"] if d == "C" else n * step[d])
            order = {}
            for dims, key in (("MCRS", "D_WEIGHT"), ("MPQ", "D_SLOT")):
                scale, strides = 1, []
                for i, (d, n, _) in enumerate(inner):
                    counts = d in dims and not (key == "D_SLOT" and i >= inside)
                    strides.append(scale if counts else 0)
                    scale *= n if counts else 1
                order[key], total = [], 0
                for (d, n, _), stride in zip(inner, strides, strict=True):
                    order[key].append(stride - total)
                    total += (n - 1) * stride
            t["BOUND"].append([n - 1 for _, n, _ in inner] + fill)
            t["D_HIGH"].append([a // self.banks for a in address])
            t["D_LOW"].append([a % self.banks for a in address])
            t["D_WEIGHT"].append(order["D_WEIGHT"] + fill)
            t["D_SLOT"].append(order["D_SLOT"] + fill)
            t["REDUCES"].append(sum(1 << i for i, (d, _, _) in enumerate(inner) if d in REDUCED))
            t["IN_TILE"].append((1 << inside) - 1)
            t["HOLDS"].append((1 << held) - 1)
            t["NIBBLE"].append(sum(1 << i for i, (d, _, _) in enumerate(inner) if d == "B"))
            t["SKIP"].append(sum(1 << i for i, (d, _, _) in enumerate(inner) if d == "Q") if "columns" in layer.spec else 0)
            start = layer.base + (s["B"] if layer.size["B"] == 2 else 0)
            assert layer.base % self.banks == 0
            t["BASE"].append((start // self.banks, start % self.banks))
            t["W_BASE"].append(self.wbase[mode])
            t["HOLD"].append(layer.hold)
            t["CHUNKS_USED"].append(len(layer.chunks))
            t["TILE_SLOTS"].append(layer.slots)
            t["SHARE"].append(self.share(layer))
            t["OFFSET"].append([[h or 0 for h in chunk] for chunk in layer.chunks] + [[0] * self.banks] * (self.chunks - len(layer.chunks)))
        return t

    def share(self, layer):
        """Results behind one output port: the pixels of a cell, or two kernel-row groups of the banked design (only Conv1 uses them)."""
        return (2 if layer.name == "conv1" else 1) if self.banked else 2

    # --- Results --------------------------------------------------------------------------------------
    def ports(self):
        """Output ports as (cell, m of the pair, pixel of the pair or None if the read selects it)."""
        if self.banked:
            return [(cluster * 12 + 3 * j, m, x) for cluster in range(8) for j in range(2) for m in range(2) for x in range(2)]
        return [(cell, m, None) for cell in range(self.cells) for m in range(2)]

    def outputs(self, layer):
        """Output coordinate (m, p, q) or None of every port, in the order in which the hardware reads the results."""
        tile, inner = layer.steps[:layer.spec["tile"]], [v for v in layer.steps[layer.spec["tile"]:] if v[0] not in REDUCED]
        ports, share = self.ports(), self.share(layer)
        for outer in itertools.product(*(range(n) for _, n, _ in tile)):
            if "columns" in layer.spec and any(d == "Q" and i < layer.spec["columns"] for (d, _, _), i in zip(tile, outer, strict=True)):
                continue
            for slot in itertools.product(*(range(n) for _, n, _ in inner)):
                at = {d: 0 for d in "MPQCRSB"}
                for (d, _, step), i in zip((*tile, *inner), (*outer, *slot), strict=True):
                    at[d] += i * step
                at["Q"] -= layer.spec.get("columns", 0)
                for select in range(share):
                    line = []
                    for cell, m, x in ports:
                        if self.banked:
                            cell += 6 * select
                            if share == 1 and cell % 12:
                                line.append(None)
                                continue
                        else:
                            x = select
                        v = next((v for v in layer.where[cell] if isinstance(v, tuple)), None)
                        conv = layer.name.startswith("conv")
                        if v is None or (x and not conv):
                            line.append(None)
                            continue
                        spot = (at["M"] + v[0] + m, at["P"] + v[1] + x * (conv and layer.paired("P")), at["Q"] + v[2] + x * (conv and layer.paired("Q")))
                        line.append(spot if all(a < layer.size[d] for a, d in zip(spot, "MPQ", strict=True)) else None)
                    yield line


# --- Generated RTL --------------------------------------------------------------------------------------
def literal(values, width):
    """Packed literal, element 0 in the low bits."""
    word = 0
    for i, v in enumerate(values):
        word |= (v & ((1 << width) - 1)) << (i * width)
    bits = max(1, len(values)) * width
    return f"{bits}'h{word:x}"


def write_rtl(design, out):
    d, t = design, design.tables()
    aw, ww = max(1, (d.depth - 1).bit_length()), max(1, (d.wbase[-1] - 1).bit_length())
    flat = lambda key: [v for row in t[key] for v in row]
    slots = 2 * d.plan["slots"]
    lines = [f"// Generated by plans.py for {d.name}. Tables per mode (Conv1-3, FC1, FC2) and loop level, level 0 innermost.", "package plan_pkg;"]
    for key, value in (("CELLS", d.cells), ("LANES", d.lanes), ("CHAIN", d.plan["chain"]), ("SLOTS", slots), ("BANKED", int(d.banked)), ("BANKS", d.banks), ("CHANNELS", d.channels),
                       ("CHUNKS", d.chunks), ("DEPTH", d.depth), ("AW", aw), ("POSITIONS", len(d.positions)), ("W_DEPTH", d.wbase[-1]), ("WW", ww), ("LEVELS", LEVELS),
                       ("PORTS", len(d.ports()))):
        lines.append(f"    localparam int {key} = {value};")
    for key, width, values in (("BOUND", 8, flat("BOUND")), ("D_HIGH", aw, flat("D_HIGH")), ("D_LOW", 6, flat("D_LOW")), ("D_WEIGHT", ww, flat("D_WEIGHT")), ("D_SLOT", 5, flat("D_SLOT")),
                               ("REDUCES", LEVELS, t["REDUCES"]), ("IN_TILE", LEVELS, t["IN_TILE"]), ("HOLDS", LEVELS, t["HOLDS"]), ("NIBBLE", LEVELS, t["NIBBLE"]), ("SKIP", LEVELS, t["SKIP"]),
                               ("BASE_HIGH", aw, [b[0] for b in t["BASE"]]), ("BASE_LOW", 6, [b[1] for b in t["BASE"]]), ("W_BASE", ww, t["W_BASE"]), ("HOLD", 5, t["HOLD"]),
                               ("CHUNKS_USED", 5, t["CHUNKS_USED"]), ("TILE_SLOTS", 5, t["TILE_SLOTS"]), ("SHARE", 2, t["SHARE"]),
                               ("OFFSET", aw, [v for mode in t["OFFSET"] for chunk in mode for v in chunk]), ("W_SKEW", 4, [s for s, _ in d.positions])):
        lines.append(f"    localparam logic [{len(values) * width - 1}:0] {key} = {literal(values, width)};")
    lines.append("endpackage")
    out.mkdir(parents=True, exist_ok=True)
    (out / "plan_pkg.sv").write_text("\n".join(lines) + "\n")

    values = d.chunks * d.banks * d.channels
    r = [f"// Generated by plans.py for {d.name}: operand wiring and mode multiplexers.",
         f"module input_route (input logic clk_i, input logic [1:0] mode_i, input logic [{values * 4 - 1}:0] window_i, output logic [{d.cells * 2 * d.lanes * 4 - 1}:0] act_o);",
         "    // hN: window register N and its delayed copies, which align the lanes of a DSP cascade."]
    for value, delay in sorted(d.history.items()):
        r.append(f"    wire [3:0] h{value}_0 = window_i[{value * 4} +: 4];")
        if delay:
            r.append(f"    logic [3:0] {', '.join(f'h{value}_{i}' for i in range(1, delay + 1))};")
            r.append("    always_ff @(posedge clk_i) begin " + " ".join(f"h{value}_{i} <= h{value}_{i - 1};" for i in range(1, delay + 1)) + " end")
    r.append(f"    logic [3:0] u [0:{len(d.operands) - 1}];")
    r.append("    always_ff @(posedge clk_i) begin")
    for sources, i in d.operands.items():
        common = Counter(filter(None, sources)).most_common()
        if not common:
            r.append(f"        u[{i}] <= '0;")
            continue
        expression = "h{}_{}".format(*common[0][0])
        for source, _ in common[1:]:
            when = " || ".join(f"mode_i == {m}" for m, s in enumerate(sources) if s == source)
            expression = f"{when} ? h{source[0]}_{source[1]} : {expression}"
        r.append(f"        u[{i}] <= {expression};")
    r.append("    end")
    for (cell, x, lane), i in d.input_of.items():
        r.append(f"    assign act_o[{((cell * 2 + x) * d.lanes + lane) * 4} +: 4] = u[{i}];")
    r += ["endmodule", "",
          f"module weight_route (input logic clk_i, input logic fc_i, input logic [7:0] load_i, input logic [{d.port - 1}:0] word_i, output logic [{d.cells * 2 * d.lanes * 4 - 1}:0] weight_o);"]
    if d.banked:
        top = max(d.skews)
        r += ["    // Cluster registers: conv modes share the word, FC gives each cluster its own part. load_i follows the lane skew.",
              f"    logic [7:0] load [0:{top}];", "    assign load[0] = load_i;"]
        r += [f"    always_ff @(posedge clk_i) load[{i}] <= load[{i - 1}];" for i in range(1, top + 1)]
        r.append(f"    logic [{d.cells * 2 * d.lanes * 4 - 1}:0] kept;")
        r.append("    always_ff @(posedge clk_i) begin")
        for (cell, pair, lane), conv in d.weight_of[0].items():
            fc, at = d.weight_of[1][cell, pair, lane], ((cell * 2 + pair) * d.lanes + lane) * 4
            source = f"word_i[{conv * 4} +: 4]"
            if fc != conv:
                source = f"fc_i ? {'4' + chr(39) + 'd0' if fc is None else f'word_i[{fc * 4} +: 4]'} : {source}"
            r.append(f"        if (load[{d.skews[lane]}][{cell // 12}]) kept[{at} +: 4] <= {source};")
        r += ["    end", "    assign weight_o = kept;"]
    else:
        r += [f"    assign weight_o[{((cell * 2 + pair) * d.lanes + lane) * 4} +: 4] = word_i[{spot * 4} +: 4];" for (cell, pair, lane), spot in d.weight_of[0].items()]
    r.append("endmodule")
    (out / "routes.sv").write_text("\n".join(r) + "\n")


# --- Vectors --------------------------------------------------------------------------------------------
def trained_network(image):
    """Weights [m][c][r][s], inputs [c][p][q] and golden sums [m][p][q] of every layer from the exported integer model."""
    read = lambda name: [int(w, 16) for w in (ARTIFACTS / name).read_text().split()]
    outputs, golden, codes, out = read(f"{image}_outputs.hex"), read(f"{image}_expected.hex"), read(f"{image}_pixels.hex"), {}
    in_at = out_at = 0
    for name, (m, c, p, q, k) in LAYERS.items():
        w = [v - 16 if v > 7 else v for v in read(f"{name}_weights.mem")]
        sums = [(v >> 4) - (1 << 32) if v >> 35 else v >> 4 for v in golden[out_at:out_at + m * p * q]]
        out[name] = (w, codes, sums)
        out_at += m * p * q
        size = m * p * q // (4 if name.startswith("conv") else 1)
        codes, in_at = outputs[in_at:in_at + size], in_at + size
    return out


def channel_order(layer, c):
    """FC1 reads words of the channels of one Conv3 pixel, as Conv3 writes them; weights follow the same order."""
    if layer.name != "fc1" or c >= 1024:
        return c
    word, rest = divmod(c, layer.word)
    return (word // 16 * layer.word + rest) * 16 + word % 16


def write_vectors(design, out, image=0):
    """load.txt: `target index address data` for the write ports. expected.txt: per layer the number of result words, then `mask data`."""
    d, net = design, trained_network(image)
    features = [[0] * d.depth for _ in range(d.banks)]
    weights = [[0] * d.wbase[-1] for _ in range(math.ceil(d.port / 72))]
    for mode, layer in enumerate(d.layers):
        w, codes, _ = net[layer.name]
        s, conv = layer.strides, layer.name.startswith("conv")
        size, k = layer.size, layer.size["R"]
        for c, p, q in itertools.product(range(size["C"]), range(size["P"]), range(size["Q"])):
            code = codes[(channel_order(layer, c) * size["P"] + p) * size["Q"] + q]
            for b in range(size["B"]):  # nibble planes, low first
                at = layer.base + (p + conv) * s["P"] + (q + conv) * s["Q"] + c // layer.word * s["C"] + b * s["B"]
                features[at % d.banks][at // d.banks] |= (code >> 4 * b & 15) << 4 * (c % layer.word)
        moving = [v for v in layer.steps if v[0] in "MCRS"]
        for word, index in enumerate(itertools.product(*(range(n) for _, n, _ in moving)) if not d.loads_once(layer) else range(8)):
            at = {x: 0 for x in "MCRS"}
            if d.loads_once(layer):
                at["M"] = 2 * index
            else:
                for (x, _, step), i in zip(moving, index, strict=True):
                    at[x] += i * step
            for spot, (_, want) in enumerate(d.positions):
                v = want.get(mode)
                if isinstance(v, tuple):
                    m, c, r, t = v[0] + at["M"], v[1] + at["C"], v[2] + at["R"], v[3] + at["S"]
                    if m < size["M"] and c < size["C"]:
                        value = w[((m * size["C"] + channel_order(layer, c)) * k + r) * k + t] & 15
                        weights[spot * 4 // 72][d.wbase[mode] + word] |= value << spot * 4 % 72
    out.mkdir(parents=True, exist_ok=True)
    load = [f"0 {i} {a:x} {v:x}" for i, bank in enumerate(features) for a, v in enumerate(bank)]
    load += [f"1 {i} {a:x} {v:x}" for i, part in enumerate(weights) for a, v in enumerate(part)]
    (out / "load.txt").write_text(f"{len(load)}\n" + "\n".join(load) + "\n")
    expected = []
    for layer in d.layers:
        sums, seen, rows = net[layer.name][2], Counter(), []
        for line in d.outputs(layer):
            mask = data = 0
            for port, spot in enumerate(line):
                if spot is not None:
                    m, p, q = spot
                    seen[spot] += 1
                    mask |= 1 << port
                    data |= (sums[(m * layer.size["P"] + p) * layer.size["Q"] + q] & 0x3FFFF) << 18 * port
            rows.append(f"{mask:x} {data:x}")
        assert len(seen) == len(sums) and set(seen.values()) == {1}, f"{layer.name}: every sum must appear exactly once"
        expected += [str(len(rows)), *rows]
    (out / "expected.txt").write_text("\n".join(expected) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["list", "rtl", "vectors"])
    parser.add_argument("plan", nargs="?", choices=list(PLANS))
    parser.add_argument("out", nargs="?", type=Path)
    parser.add_argument("--image", type=int, default=0)
    args = parser.parse_args()
    if args.command == "list":
        for name in PLANS:
            d = Design(name)
            print(f"{name}: {d.banks} banks, {d.chunks} reads per window, {d.port} weight bits, {d.wbase[-1]} weight words, {len(d.operands)} input operands, "
                  f"up to {max(len(set(filter(None, s))) for s in d.operands)} sources, compute " + " ".join(str(l.compute) for l in d.layers))
        return
    design = Design(args.plan)
    if args.command == "rtl":
        write_rtl(design, args.out)
    else:
        write_vectors(design, args.out, args.image)


if __name__ == "__main__":
    main()
