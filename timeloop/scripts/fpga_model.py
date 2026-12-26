#!/usr/bin/env python3
"""Analytical model and design-space screening for a spatial TinyCNV accelerator on XCZU9EG.

The model is independent of any RTL implementation. It derives, for one architecture point:

* per-layer cycles from the spatial mapping, output tiling, the weight-port, feature-bandwidth and drain
  bounds and drain/compute overlap, for four dataflows. Lanes inside a PE always reduce C, or C/S/R.
    os (output stationary): rows <- M (x P), columns <- P x Q; partial sums stay in the PE.
    ws (weight stationary): rows <- M (x P), columns <- C/S/R; weights stay while output pixels stream. A line
                            buffer (two feature rows) forms the kernel window, so each pixel is read once per pass.
    is (input stationary):  rows <- P x Q, columns <- C/S/R; inputs stay while output channels stream.
    rs (row-stationary-inspired): rows <- kernel rows R (x C or M), columns <- P (x M); each PE slides a
                            kernel row along Q. Unlike Eyeriss, the row may be spread over lanes and FC layers
                            are weight stationary. ws, is and rs accumulate in banks outside the PEs. For FC layers
                            they all use rows <- M, columns <- C;
* traffic per storage level and data reuse;
* relative dynamic energy with the coefficient rule of arch/ert.yaml (units: one 16-bit read of a
  0.5 KB register file);
* FPGA resources estimated from UltraScale+ primitives (LUT6, CARRY8, FF, LUTRAM, RAMB36/RAMB18, DSP48E2).

Device capacities are verified (DS891 v1.11.1, Table 3); every per-component LUT/FF figure below is an
estimate. `screen` enumerates the search space, removes infeasible points, and shortlists the array shapes
that stay near-fastest when the LUT estimates are wrong. Standard library only.
"""

import argparse
import csv
import itertools
import json
import math
import multiprocessing
from functools import cache, lru_cache
from pathlib import Path

# --- Verified device capacities: XCZU9EG (DS891 v1.11.1, Table 3) -------------------------------------
DEVICE = {"part": "xczu9eg-ffvb1156-2-e", "lut": 274_080, "ff": 548_160, "bram36": 912,
          "dsp": 2_520, "lutram_luts": 144_000, "uram": 0}
CLOCK_MHZ = 100.0  # project implementation target (10 ns); latency below assumes it
BRAM36_SHAPES = [(1, 32768), (2, 16384), (4, 8192), (9, 4096), (18, 2048), (36, 1024), (72, 512)]
BRAM18_BITS, BRAM18_MAX_WIDTH = 18_432, 36

# --- Workload: course specification Section 2.1, W4 weights, A4 activations, 8-bit RGB input ----------
LAYERS = {  # name: M, C, P, Q, R, S, input bits
    "conv1": {"M": 16, "C": 3, "P": 32, "Q": 32, "R": 3, "S": 3, "in_bits": 8},
    "conv2": {"M": 32, "C": 16, "P": 16, "Q": 16, "R": 3, "S": 3, "in_bits": 4},
    "conv3": {"M": 64, "C": 32, "P": 8, "Q": 8, "R": 3, "S": 3, "in_bits": 4},
    "fc1": {"M": 64, "C": 1024, "P": 1, "Q": 1, "R": 1, "S": 1, "in_bits": 4},
    "fc2": {"M": 10, "C": 64, "P": 1, "Q": 1, "R": 1, "S": 1, "in_bits": 4},
}
TOTAL_MACS = 2_867_840
WEIGHT_BITS = 4
PSUM_BITS = 18  # H01 worst-case bound 107,520 (FC1) < 2^17
THRESHOLD_BITS = 18  # thresholds lie inside the same bound, plus a sentinel
CHANNELS_WITH_THRESHOLDS = 16 + 32 + 64 + 64
TOTAL_WEIGHT_BITS = sum(l["M"] * l["C"] * l["R"] * l["S"] for l in LAYERS.values()) * WEIGHT_BITS
FEATURE_PAGE_BITS = 3 * 32 * 32 * 8  # largest live tensor (Conv1 input); outputs are pooled first
ACC_DEPTH = 1024  # WS partial sums per row: one Conv1 output channel (32 x 32)
TILE_OVERHEAD = 2  # cycles per output tile to clear/flush the pipeline (assumption)
FLEXIBLE_ROWS = False  # ws and is: optimize how rows are shared by channels and pixels. False reproduces the first sweep
MODEL_VERSION = 2  # part of every run's input hash; raise it when results of older models become invalid


def macs(layer):
    l = LAYERS[layer]
    return l["M"] * l["C"] * l["P"] * l["Q"] * l["R"] * l["S"]


def outputs(layer):
    l = LAYERS[layer]
    return l["M"] * l["P"] * l["Q"]


def stored_outputs(layer):
    """Codes written back to the feature buffer: conv outputs after 2x2 max-pool, FC1 codes, no FC2."""
    if layer.startswith("conv"):
        return outputs(layer) // 4
    return outputs(layer) if layer == "fc1" else 0


# --- Relative energy (same rule as arch/ert.yaml and scripts/make_arch.py) ----------------------------
RF_REF_BYTES, SRAM_REF_BYTES = 512, 108 * 1024
E_BIT_HOP = 2 / (16 * 5.5)
BRAM_MACRO_BYTES = 18 * 1024 / 8  # a wide port reads many 18 Kb macros, a narrow one selects a single macro


def storage_energy(bits, base, capacity_bytes, ref_bytes):
    """Energy of one access of `bits` to a store of `capacity_bytes` (relative units)."""
    return bits / 16 * base * math.sqrt(capacity_bytes / ref_bytes)


def e_bram(bits):
    """One block-RAM access: weights, features and ws partial sums alike pay for the macro they come from."""
    return storage_energy(bits, 6, BRAM_MACRO_BYTES, SRAM_REF_BYTES)


def e_small(bits, words):
    """One access to a register or LUTRAM store of `words` x `bits`: PE slots, line buffers, is/rs banks."""
    return storage_energy(bits, 1, words * bits / 8, RF_REF_BYTES)


def e_mult(in_bits):
    return 0.75 * in_bits * WEIGHT_BITS / 256  # 16x16 multiplier = 0.75


def e_add(bits):
    return 0.25 * bits / 16


# --- Spatial mapping ----------------------------------------------------------------------------------
@cache
def conv_spatial(rows, cols, layer):
    """Best output-stationary placement: rows <- M (rm) x P (rp), columns <- P (cp) x Q (cq)."""
    l = LAYERS[layer]
    best = None
    for rm in range(1, min(rows, l["M"]) + 1):
        for rp in range(1, min(rows // rm, l["P"]) + 1):
            for cq in range(1, min(cols, l["Q"]) + 1):
                # P is placed on one array axis only (rows via rp, or columns via cp): a dimension
                # cannot occupy both mesh axes of one Timeloop level.
                cp = 1 if rp > 1 else max(1, min(cols // cq, l["P"]))
                steps = math.ceil(l["P"] / (rp * cp)) * math.ceil(l["Q"] / cq)
                key = (math.ceil(l["M"] / rm) * steps, rp, cp, -cq)  # fewest steps, then no P fold
                if best is None or key < best[0]:
                    best = (key, {"rm": rm, "rp": rp, "cp": cp, "cq": cq, "steps": steps})
    return best[1]


@cache
def fc_spatial(rows, cols, layer):
    """FC output neurons on both axes; rm x cm must divide M so that Timeloop can use it as well."""
    m = LAYERS[layer]["M"]
    pairs = [(rm, cm) for rm in range(1, min(rows, m) + 1) for cm in range(1, min(cols, m) + 1)
             if m % (rm * cm) == 0]
    rm, cm = max(pairs, key=lambda p: (p[0] * p[1], p[0]))
    return {"rm": rm, "cm": cm}


def kernel_splits(limit, size):
    """Parallelism over one kernel dimension: 1 or the whole kernel (a 2-way split of 3 idles a lane)."""
    return [1, size] if 1 < size <= limit else [1]


@cache
def ws_spatial(rows, cols, lanes, mode, layer):
    """Weight-stationary placement: rows <- M, columns and lanes <- C/S/R with the fewest reduction steps."""
    l = LAYERS[layer]
    best = None
    lane_opts = [(lc, ls, lr) for lc in range(1, min(lanes, l["C"]) + 1)
                 for ls in ([1] if mode == "c" else kernel_splits(lanes // lc, l["S"]))
                 for lr in ([1] if mode == "c" else kernel_splits(lanes // (lc * ls), l["R"]))]
    for lc, ls, lr in lane_opts:
        for cs in kernel_splits(cols, l["S"] // ls):
            for cr in kernel_splits(cols // cs, l["R"] // lr):
                cc = min(cols // (cs * cr), math.ceil(l["C"] / lc))
                red = math.ceil(l["C"] / (lc * cc)) * (l["S"] // (ls * cs)) * (l["R"] // (lr * cr))
                key = (red, lc * ls * lr * cc * cs * cr)
                if best is None or key < best[0]:
                    best = (key, {"rm": min(rows, l["M"]), "lc": lc, "ls": ls, "lr": lr, "cc": cc, "cs": cs, "cr": cr, "red": red})
    return best[1]


@cache
def lane_split(lanes, mode, layer, passes):
    """Reduction cycles per output with `lanes` products per PE per cycle (mode c: C only; crs: C,S,R)."""
    l = LAYERS[layer]
    best = None
    for lc in range(1, min(lanes, l["C"]) + 1):
        for ls in ([1] if mode == "c" else kernel_splits(lanes // lc, l["S"])):
            for lr in ([1] if mode == "c" else kernel_splits(lanes // (lc * ls), l["R"])):
                red = (math.ceil(l["C"] / lc) * math.ceil(l["S"] / ls) * math.ceil(l["R"] / lr)
                       * passes)
                key = (red, lc * ls * lr)
                if best is None or key < best[0]:
                    best = (key, {"lc": lc, "ls": ls, "lr": lr, "red": red, "used": lc * ls * lr})
    return best[1]


DRAIN_PER_ROW = {"one": 0, "row": 1, "row2": 2, "row4": 4}


def drain_units(cfg):
    """Threshold/pool units draining finished outputs: one shared unit, or 1/2/4 per array row."""
    return DRAIN_PER_ROW[cfg["drain"]] * cfg["rows"] or 1


# --- Feature banking and DSP packing ------------------------------------------------------------------
def bank_of(p, q, a, b):
    """Bank of pixel (p, q) for an a x b read window; any contiguous window touches each bank once."""
    return (p % a) * b + q % b


def dsp_pack4(w0, w1, a0, a1):
    """Four W4 x A4 products from one 27 x 18 signed multiplication (2 weights x 2 inputs).

    Fields sit 11 bits apart. A negative field borrows one from the field above it, so each upper
    field is corrected with the sign of the field below: the LUT cost counted in `resources`."""
    x, y = w0 + (w1 << 22), a0 + (a1 << 11)
    assert -(1 << 26) <= x < 1 << 26 and 0 <= y < 1 << 17
    product, fields = x * y, []
    for _ in range(4):
        field = ((product & 0x7FF) ^ 0x400) - 0x400
        fields.append(field)
        product = (product - field) >> 11
    return tuple(fields)


# --- Performance --------------------------------------------------------------------------------------
@cache
def shared_rows(dataflow, rows, mult, layer):
    """Fewest-step split of the rows: ws over channels M and pixel rows P; is over P, Q and up to four channels.

    A DSP with four products needs an even number of channels (two weights) and of pixels (two inputs); with two products it needs
    a pair along the operand that is not shared."""
    l = LAYERS[layer]
    channels = {"dsp2": 2 if dataflow == "ws" else 1, "dsp4": 2}.get(mult, 1)
    pixels = {"dsp2": 2 if dataflow == "is" else 1, "dsp4": 2}.get(mult, 1)
    best = None
    for m in range(channels, min(rows, l["M"] if dataflow == "ws" else 4) + 1, channels):
        for p in range(1, min(rows // m, l["P"]) + 1):
            for q in [1] if dataflow == "ws" else sorted({min(rows // (m * p), l["Q"]), max(1, min(rows // (m * p), l["Q"]) // 2 * 2)}):
                if p * q % pixels:
                    continue
                key = (math.ceil(l["M"] / m) * math.ceil(l["P"] / p) * math.ceil(l["Q"] / q), m * p * q, -m if dataflow == "ws" else m, abs(p - q))
                if best is None or key < best[0]:
                    best = (key, {"M": m, "P": p, **({} if dataflow == "ws" else {"Q": q})})
    return best[1] if best else {"M": 1, "P": 1, "Q": 1}


def chain_map(dataflow, rows, cols, lanes, mode, mult, layer):
    """Placement for the dataflows that accumulate outside the PE: array axes X and Y, and lanes."""
    l = LAYERS[layer]
    if layer.startswith("fc"):
        # FC neurons share one input and never share a weight, so DSPs packed around a shared weight are half used.
        m = ws_spatial(rows // 2 if (dataflow, mult) in (("is", "dsp2"), ("is", "dsp4"), ("ws", "dsp4")) else rows,
                       cols // 2 if (dataflow, mult) == ("rs", "dsp4") else cols, lanes, mode, layer)
        return {**m, "X": {"C": m["cc"]}, "Y": {"M": m["rm"]}}
    if dataflow in ("ws", "is"):
        m = ws_spatial(rows, cols, lanes, mode, layer)
        x = {"C": m["cc"], "R": m["cr"], "S": m["cs"]}
        if FLEXIBLE_ROWS or mult == "dsp4":
            return {**m, "X": x, "Y": shared_rows(dataflow, rows, mult, layer)}
        if dataflow == "ws":
            return {**m, "X": x, "Y": {"M": m["rm"], "P": min(rows // m["rm"], l["P"])}}
        pq = min(((p, min(rows // p, l["Q"])) for p in range(1, min(rows, l["P"]) + 1)),
                 key=lambda v: (math.ceil(l["P"] / v[0]) * math.ceil(l["Q"] / v[1]), v[0] * v[1], abs(v[0] - v[1])))
        return {**m, "X": x, "Y": {"P": pq[0], "Q": pq[1]}}
    best = None
    for ls in [1] if mode == "c" else kernel_splits(lanes, l["S"]):
        lc = min(lanes // ls, l["C"])
        for cc in range(1, min(rows // 3, math.ceil(l["C"] / lc)) + 1):
            free = rows // (3 * cc)
            options = [(rm, 1) for rm in range(1, min(free, l["M"]) + 1)]
            options += [(1, cm) for cm in range(2, min(cols, l["M"]) + 1)]  # M occupies one axis only
            for rm, cm in options:
                cp = min(cols // cm, l["P"])
                steps = math.ceil(l["C"] / (lc * cc)) * (3 // ls) * math.ceil(l["M"] / (rm * cm)) * math.ceil(l["P"] / cp)
                key = (steps, cc * rm * cm * cp, cm)
                if best is None or key < best[0]:
                    best = (key, {"X": {"P": cp, "M": cm}, "Y": {"R": 3, "C": cc, "M": rm}, "lc": lc, "ls": ls, "lr": 1,
                                  "red": math.ceil(l["C"] / (lc * cc)) * (3 // ls)})
    return best[1]


def chain_perf(cfg, layer):
    return chain_work(cfg["dataflow"], cfg["rows"], cfg["cols"], cfg["lanes"], cfg["lane_mode"], cfg.get("mult", "lut"),
                      cfg["conv1"] == "nibble", layer)


@lru_cache(maxsize=64)  # the screen revisits one array for hundreds of port and drain options
def chain_work(df, rows, cols, lanes, mode, mult, nibble, layer):
    """Work and traffic of one output tile for ws, is and rs.

    `loads` input windows are read per tile, one every `hold` cycles; a window held for several cycles can
    be read over several cycles from fewer banks. ws reads a pixel once per pass and keeps `line_rows` rows in
    LUTRAM (`line_ops` words read and written). `unique` counts the words the banks deliver
    per window and `raw` the words Timeloop v3 reads: it shares overlapping pixels between PEs, but not
    between the lanes of a PE."""
    l = LAYERS[layer]
    m = chain_map(df, rows, cols, lanes, mode, mult, layer)
    x, y = m["X"], m["Y"]
    passes = 2 if layer == "conv1" and nibble else 1
    lane = m["lc"] * m["ls"] * m["lr"]
    lc = m["lc"] * x.get("C", 1) * y.get("C", 1)
    par = {d: x.get(d, 1) * y.get(d, 1) for d in "MPQ"}
    tiles_of = {d: math.ceil(l[d] / par[d]) for d in "MPQ"}
    hold, line_rows, fill = 1, 0, 0
    if layer.startswith("fc") or df == "ws":
        kernel = (m["lr"] * m["cr"], m["ls"] * m["cs"])
        pixels = tiles_of["P"] * l["Q"]
        tiles, compute = tiles_of["M"], m["red"] * passes * pixels
        weights = par["M"] * lane * math.prod(x.values()) * m["red"]
        loads, window = compute, (kernel[0] + par["P"] - 1, kernel[1])
        raw = (m["cr"] + par["P"] - 1) * m["cs"] * m["lr"] * m["ls"] * lc
        acc_ops, banks = compute, par["M"] * par["P"]
        if kernel != (1, 1):  # line buffer and shift registers: only the newest pixel of each row is read
            window, line_rows = (par["P"], 1), kernel[0] - 1
            fill = l["Q"] + 1 if line_rows else 1  # first window of a tile needs one more row and pixel
    elif df == "is":
        kernel = (m["lr"] * m["cr"], m["ls"] * m["cs"])
        hold, loads = tiles_of["M"], m["red"] * passes
        tiles, compute = tiles_of["P"] * tiles_of["Q"], loads * hold
        weights = par["M"] * lane * math.prod(x.values()) * compute  # multicast to every row, re-read for every tile
        window = (kernel[0] + par["P"] - 1, kernel[1] + par["Q"] - 1)
        raw = (m["cr"] + par["P"] - 1) * (m["cs"] + par["Q"] - 1) * m["lr"] * m["ls"] * lc
        acc_ops, banks = compute, par["M"] * par["P"] * par["Q"]
    else:
        hold = 3 // m["ls"]
        channel_steps = m["red"] // hold
        tiles, compute = tiles_of["M"] * tiles_of["P"], m["red"] * passes * l["Q"]
        weights = 9 * par["M"] * lc * channel_steps  # kernel rows are multicast along P and kept over Q
        loads, window = channel_steps * passes * (l["Q"] + 2), (par["P"] + 2, 1)
        raw = window[0] * m["ls"] * lc
        acc_ops, banks = compute // hold, par["M"] * par["P"]
    unique = window[0] * window[1] * lc
    # Timeloop's own sharing depends on the placement, so the count without any sharing is kept as well.
    kernel = (1, 1) if layer.startswith("fc") else (3, 1) if df == "rs" else (m["cr"], m["cs"])
    unshared = par["P"] * (par["Q"] if df == "is" else 1) * kernel[0] * kernel[1] * m["lr"] * m["ls"] * lc
    halo = unique / raw
    if df == "rs" and m["ls"] == 3 and not layer.startswith("fc"):
        halo *= (l["Q"] + 2) / l["Q"]  # one new pixel per step plus the first window, against three per step
    across = math.ceil(window[1] / hold)
    serial = (math.ceil(window[0] / max(1, hold // window[1])), across)
    active = math.prod(x.values()) * math.prod(y.values())
    return {"tiles": tiles, "compute": compute, "weights": weights, "used": lane, "lc": lc, "active": active,
            "window": serial, "delivered": math.ceil(unique / hold), "halo": halo, "unshared": unshared / raw, "unshared_rate": math.ceil(unshared / hold), "input_fetch": tiles * loads * unique,
            "acc_ops": tiles * acc_ops * banks, "acc_banks": banks, "hold": hold,
            "line_rows": line_rows, "line_ops": tiles * loads * lc * line_rows if line_rows else 0, "fill": fill, "mapping": m}


def hops(cfg, layer):
    """PEs that one weight and one input word pass: multicast weights cross the axis that shares them."""
    is_conv = cfg.get("dataflow", "os") == "is" and layer.startswith("conv")  # every row shares the weights
    return cfg["rows"] if is_conv else cfg["cols"], cfg["rows"]


def accumulator(cfg):
    """Banks and words per bank of the partial-sum store outside the PEs."""
    return (max(chain_perf(cfg, n)["acc_banks"] for n in LAYERS), {"ws": ACC_DEPTH, "is": 64, "rs": 32}[cfg["dataflow"]])


def spatial(cfg, layer):
    """Output-stationary mapping, pixel window read per cycle and input words delivered without halo sharing."""
    rows, cols, lanes, mode = cfg["rows"], cfg["cols"], cfg["lanes"], cfg["lane_mode"]
    m = lane_split(lanes, mode, layer, 1)
    if layer.startswith("fc"):
        # A packed DSP multiplies two weights by two inputs. FC neurons share one input, so only one
        # column of each packed pair is usable.
        return {**fc_spatial(rows, cols // 2 if cfg.get("mult") == "dsp4" else cols, layer), **m}, (1, 1), m["used"]
    sp = conv_spatial(rows, cols, layer)
    # Lanes over S/R widen the window by a halo that neighbouring PEs share, so they add ls-1 columns
    # and lr-1 rows rather than multiplying.
    window = (sp["rp"] * sp["cp"] + m["lr"] - 1, sp["cq"] + m["ls"] - 1)
    return {**sp, **m}, window, sp["rp"] * sp["cp"] * sp["cq"] * m["used"]


def feature_words(cfg):
    """Input words per cycle that the feature buffer supplies (peak demand x `fbw`)."""
    return max(1, math.floor(cfg.get("fbw", 1) * max(
        spatial(cfg, n)[2] if cfg.get("dataflow", "os") == "os" else chain_perf(cfg, n)["delivered"] for n in LAYERS)))


def layer_perf(cfg, layer):
    l = LAYERS[layer]
    chain = chain_perf(cfg, layer) if cfg.get("dataflow", "os") != "os" else None
    nibble = layer == "conv1" and cfg["conv1"] == "nibble"
    passes = 2 if nibble else 1
    in_bits = 4 if nibble else l["in_bits"]
    slots = 1
    if chain:
        m, window, delivered, used, lc = (chain[k] for k in ("mapping", "window", "delivered", "used", "lc"))
        tiles, compute, weight_codes_tile, active = (chain[k] for k in ("tiles", "compute", "weights", "active"))
    else:
        m, window, delivered = spatial(cfg, layer)
        used, lc = m["used"], m["lc"]
        red = m["red"] * passes
        if layer.startswith("conv"):
            slots = min(cfg["slots"], m["steps"])
            tiles = math.ceil(l["M"] / m["rm"]) * math.ceil(m["steps"] / slots)
            compute = slots * red
            weight_codes_tile = m["rm"] * used * red  # one weight per row and lane per reduction step
            active = m["rm"] * m["rp"] * m["cp"] * m["cq"]
        else:
            tiles = math.ceil(l["M"] / (m["rm"] * m["cm"]))
            compute = red
            weight_codes_tile = m["rm"] * m["cm"] * used * red  # batch 1: no weight reuse
            active = m["rm"] * m["cm"]
    t_weight = math.ceil(weight_codes_tile * WEIGHT_BITS / cfg["wbits"])  # double-buffered: averaged over a tile
    t_input = compute if cfg.get("fbw", 1) == 1 else math.ceil(compute * delivered / feature_words(cfg))
    t_compute = max(compute, t_weight, t_input)
    t_drain = math.ceil(outputs(layer) / tiles / drain_units(cfg))
    per_tile = (max(t_compute, t_drain) if cfg["overlap"] else t_compute + t_drain) + TILE_OVERHEAD
    per_tile += chain["fill"] if chain else 0
    cycles = tiles * per_tile + (t_drain if cfg["overlap"] else 0)
    streams = window[0] * window[1]
    compute_cycles = tiles * compute
    bound = ("drain" if t_drain > t_compute else "weights" if t_weight > max(compute, t_input)
             else "inputs" if t_input > compute else "compute")
    return {"cycles": cycles, "compute_cycles": compute_cycles,
                "ideal": math.ceil(macs(layer) / (cfg["rows"] * cfg["cols"] * cfg["lanes"])),
                "tiles": tiles, "slots": slots, "red": compute // slots, "lanes_used": used, "active_pes": active,
                "streams": streams, "window": window, "delivered": delivered, "lc": lc, "in_bits": in_bits,
                "weight_fetch": tiles * weight_codes_tile, "input_fetch": chain["input_fetch"] if chain else compute_cycles * streams * lc,
                "halo": chain["halo"] if chain else streams * lc / delivered, "unshared": chain["unshared"] if chain else 1, "acc_ops": chain["acc_ops"] if chain else 0,
                "hold": chain["hold"] if chain else 1, "fill": chain["fill"] if chain else 0,
                "line_ops": chain["line_ops"] if chain else 0,
                "line_bits": chain["line_rows"] * lc * in_bits if chain else 0,
                "bound": bound, "mapping": {**m, "slots": slots}}


def psum_energy(cfg, layer, perf):
    """Partial-sum energy by the same rules for every dataflow, split by what Timeloop counts itself.

    pe: each PE update adds once and reads and writes the PE's 18-bit sum. chain (ws, is, rs): the sum moves
    one PE per hop, and each bank access reads, adds and writes. result: every finished output is read once,
    compared with 15 thresholds, and crosses the wires to its drain unit."""
    df = cfg.get("dataflow", "os")
    updates = operations(cfg, layer) / perf["lanes_used"]
    pe = 2 * updates * e_small(PSUM_BITS, cfg["slots"])
    acc = chain = 0
    wires = cfg["cols"] / 2 if df == "os" else 0  # the other dataflows finish in banks at the array edge
    if df != "os":
        acc = e_bram(PSUM_BITS) if df == "ws" else e_small(PSUM_BITS, accumulator(cfg)[1])
        moves = updates / (perf["hold"] if df == "rs" else 1)  # rs sums a kernel row first
        chain = moves * PSUM_BITS * E_BIT_HOP + perf["acc_ops"] * e_add(PSUM_BITS)
        if df == "rs" and perf["hold"] > 1:
            chain += moves * e_add(PSUM_BITS)
    if cfg["drain"] == "one":
        wires += cfg["rows"] / 2
    thresholds = 15 * e_add(PSUM_BITS) if layer != "fc2" else 0
    return {"pe": pe, "chain": chain, "bank": 2 * perf["acc_ops"] * acc,
            "result": outputs(layer) * ((acc or e_small(PSUM_BITS, cfg["slots"])) + thresholds
                                        + wires * PSUM_BITS * E_BIT_HOP)}


def operations(cfg, layer):
    """Multiplications issued: Conv1 takes two 4-bit passes in nibble mode."""
    return macs(layer) * (2 if layer == "conv1" and cfg["conv1"] == "nibble" else 1)


def mac_energy(cfg, layer, perf):
    """Multipliers, adder trees and the PE's 18-bit accumulation; LUT and DSP multipliers cost the same."""
    mac_bits = 8 if cfg["conv1"] == "wide" else 4  # multipliers are sized for the widest layer
    n = operations(cfg, layer)
    updates = n / perf["lanes_used"]
    return n * e_mult(mac_bits) + (n - updates) * e_add(mac_bits + 4 + 2) + updates * e_add(PSUM_BITS)


def supply_energy(cfg, layer, perf, weight_reads, input_reads):
    """Block-RAM reads, line buffer and array wires for the given numbers of weight and input words."""
    weight_hops, input_hops = hops(cfg, layer)
    in_bits = perf["in_bits"]
    return {"weights": weight_reads * e_bram(WEIGHT_BITS),
            "inputs": input_reads * e_bram(in_bits) + stored_outputs(layer) * e_bram(4)
                      + 2 * perf["line_ops"] * e_small(in_bits, LAYERS[layer]["Q"]),
            "network": (weight_reads * WEIGHT_BITS * weight_hops + input_reads * in_bits * input_hops) * E_BIT_HOP}


def energy(cfg, layer, perf):
    """Relative dynamic data-movement energy of one layer (ERT units): a proxy for ranking, not FPGA energy."""
    psum = psum_energy(cfg, layer, perf)
    return {"mac": mac_energy(cfg, layer, perf), "psum": psum["pe"] + psum["chain"] + psum["bank"],
            "result": psum["result"], **supply_energy(cfg, layer, perf, perf["weight_fetch"], perf["input_fetch"])}


# --- FPGA resources (estimates from UltraScale+ primitives, UG574 CLB structure) ----------------------
def bram36_for(width, depth):
    return min(math.ceil(width / w) * math.ceil(depth / d) for w, d in BRAM36_SHAPES)


def resources(cfg, perfs):
    rows, cols, lanes, slots = cfg["rows"], cfg["cols"], cfg["lanes"], cfg["slots"]
    pes = rows * cols
    mac_bits = 8 if cfg["conv1"] == "wide" else 4
    prod_bits = mac_bits + WEIGHT_BITS
    # Per lane: LUT multiplier ~ a*b LUT6 (4x4 -> 16, 8x4 -> 32), zero-gating detect/isolate ~ 6 LUTs.
    # With DSPs the multiplier leaves the fabric: one product per DSP keeps the gating LUTs; four packed
    # products share operands (no gating) and need about 8 correction LUTs for three of the four fields.
    mult = cfg.get("mult", "lut")
    lut_lane = {"lut": mac_bits * WEIGHT_BITS + 6, "dsp1": 6, "dsp2": 6, "dsp4": 6}[mult]
    dsp = {"lut": 0, "dsp1": pes * lanes, "dsp2": math.ceil(pes * lanes / 2), "dsp4": math.ceil(pes * lanes / 4)}[mult]
    df = cfg.get("dataflow", "os")
    lut_tree = (lanes - 1) * (prod_bits + 2)
    lut_acc = PSUM_BITS + (PSUM_BITS * math.ceil(slots / 4) if slots > 1 else 0) + 4
    ff_pe = PSUM_BITS * slots * (2 if cfg["overlap"] else 1) + lanes * (WEIGHT_BITS + mac_bits) \
        + (PSUM_BITS if lanes > 1 else 0)
    acc_banks = 0
    if df != "os":  # pipelined 18-bit partial-sum chain; the stationary operand is double-buffered
        acc_banks, acc_depth = cfg.get("acc") or accumulator(cfg)
        lut_acc = PSUM_BITS
        held = {"ws": 2 * WEIGHT_BITS + mac_bits, "is": WEIGHT_BITS + 2 * mac_bits, "rs": 6 * WEIGHT_BITS + 3 * mac_bits}[df]
        ff_pe = PSUM_BITS * (2 if lanes > 1 else 1) + lanes * held
        if df == "rs":  # 3:1 selection of kernel taps and pixels per lane, and a local accumulator
            lut_lane += WEIGHT_BITS + mac_bits
            lut_acc += PSUM_BITS
            ff_pe += PSUM_BITS
    lut_pe = lanes * lut_lane + lut_tree + lut_acc

    drain = drain_units(cfg)
    mux_in = math.ceil((acc_banks or pes * slots) / drain)
    lut_mux = PSUM_BITS * max(0, mux_in - 1) / 3  # 4:1 mux per LUT6
    ff_mux = PSUM_BITS * math.ceil(math.log(max(mux_in, 2), 4))  # one pipeline stage per 4:1 level
    # With channels on the rows (os, ws) a row's units need only its thresholds; is and rs units serve any channel.
    ch_unit = math.ceil(CHANNELS_WITH_THRESHOLDS / (rows if cfg["drain"] != "one" and df in ("os", "ws") else 1))
    lut_thr_store = math.ceil(15 * THRESHOLD_BITS / 2) * math.ceil(ch_unit / 32)  # LUTRAM, 32x2 b per LUT
    lut_unit = lut_mux + lut_thr_store + 15 * 10 + 10 + 16  # comparators, encoder, max-pool
    ff_unit = ff_mux + 40

    windows = [p["window"] for p in perfs.values()]
    irregular = any(side & (side - 1) for w in windows for side in w)
    if cfg.get("banks", "exact") == "pow2":
        windows, irregular = [tuple(1 << (side - 1).bit_length() for side in w) for w in windows], False
    streams = math.ceil(cfg.get("fbw", 1) * max(a * b for a, b in windows))
    bank_bits = max(p["lc"] * p["in_bits"] for p in perfs.values())  # one pixel, lc channels
    bram18_bank = max(math.ceil(bank_bits / BRAM18_MAX_WIDTH),
                      math.ceil(2 * FEATURE_PAGE_BITS / streams / BRAM18_BITS))
    rot = streams * bank_bits * max(1, math.ceil(math.log2(max(streams, 2)) / 2))  # bank -> column rotation
    # Rotation network plus one address generator per bank. Window sides that are not powers of two need
    # modulo/divide tables (5-bit coordinates) and an uneven rotation.
    lut_feat = 1.5 * rot + streams * 40 if irregular else rot + streams * 20
    ff_feat = streams * bank_bits

    depth = math.ceil(TOTAL_WEIGHT_BITS / cfg["wbits"])
    lut_weight = cfg["wbits"]  # word select/align towards the rows
    if cfg.get("wstore", "bram") == "lutram":  # RAM64X1 per bit and 64 words, 4:1 muxing per LUT6
        weight_bram, banks64 = 0, math.ceil(depth / 64)
        lutram_weight = cfg["wbits"] * banks64
        lut_weight += lutram_weight + cfg["wbits"] * math.ceil((banks64 - 1) / 3)
    else:
        weight_bram, lutram_weight = bram36_for(cfg["wbits"], depth), 0
    acc_bram = lut_accbuf = lutram_acc = 0
    if df == "ws":  # 1024 x 18 b per bank fills one RAMB18; two pages when draining overlaps compute
        acc_bram = acc_banks * (1 if cfg["overlap"] else 0.5)
    elif df != "os":  # shallow banks in RAM64M8 (seven 64-deep bits per 8 LUTs)
        lutram_acc = acc_banks * 24 * math.ceil(acc_depth * (2 if cfg["overlap"] else 1) / 64)
    if df != "os":
        lut_accbuf = acc_banks * PSUM_BITS + lutram_acc
    # ws line buffer: 32-deep simple dual-port LUTRAM (14 bits per 8 LUTs) and a register for every window bit.
    line_bits = max(p["line_bits"] for p in perfs.values())
    lutram_line = math.ceil(line_bits / 14) * 8
    ff_line = math.ceil(4.5 * line_bits)  # 3 x 3 window over 2 stored rows
    lut_ctrl, ff_ctrl = 1500, 1500  # FSM, counters, address generation (assumption)

    lut = pes * lut_pe + drain * lut_unit + lut_feat + lut_weight + lut_accbuf + lutram_line + lut_ctrl
    ff = pes * ff_pe + drain * ff_unit + ff_feat + cfg["wbits"] + ff_line + ff_ctrl
    bram36 = weight_bram + acc_bram + streams * bram18_bank / 2
    return {"lut": round(lut), "ff": round(ff), "bram36": bram36, "dsp": dsp,
                "lut_pe_total": pes * lut_pe, "lutram": drain * lut_thr_store + lutram_weight + lutram_acc + lutram_line, "lutram_line": lutram_line, "drain_mux_inputs": mux_in,
                "fanout": max(rows, cols), "feature_banks": streams, "bank_bits": bank_bits,
                "weight_bram36": weight_bram, "lut_per_pe": lut_pe, "ff_per_pe": ff_pe}


# --- Whole design point -------------------------------------------------------------------------------
def evaluate(cfg):
    perfs = {name: layer_perf(cfg, name) for name in LAYERS}
    energies = {name: energy(cfg, name, perfs[name]) for name in LAYERS}
    res = resources(cfg, perfs)
    cycles = sum(p["cycles"] for p in perfs.values())
    e_total = sum(sum(e.values()) for e in energies.values())
    mac_lanes = cfg["rows"] * cfg["cols"] * cfg["lanes"]
    return {"cfg": cfg, "perfs": perfs, "energies": energies, "res": res, "cycles": cycles,
                "latency_us": cycles / CLOCK_MHZ, "energy": e_total, "mac_lanes": mac_lanes,
                "util": TOTAL_MACS / (cycles * mac_lanes),
                "conv_util": min(macs(n) / (perfs[n]["cycles"] * mac_lanes) for n in ("conv2", "conv3"))}


DEFAULTS = {"dataflow": "os", "mult": "lut", "wstore": "bram", "banks": "exact", "fbw": 1}


def flat(r):
    c, res = {**DEFAULTS, **r["cfg"]}, r["res"]
    pct = {f"{k}_pct": round(100 * res[v] / DEVICE[v], 1)
           for k, v in (("lut", "lut"), ("ff", "ff"), ("bram", "bram36"), ("dsp", "dsp"))}
    return {**c, "mac_lanes": r["mac_lanes"], "cycles": r["cycles"], "latency_us": round(r["latency_us"], 2),
            "util": round(r["util"], 3), "conv23_util": round(r["conv_util"], 3), "energy": round(r["energy"]),
            **{k: res[k] for k in ("lut", "ff", "bram36", "dsp", "lutram", "lut_pe_total")}, **pct,
            **{k: res[k] for k in ("drain_mux_inputs", "feature_banks", "fanout")},
            **{f"{n}_cycles": p["cycles"] for n, p in r["perfs"].items()}}


# Budgets are preferences (docs/MILESTONE_2_PLAN.md); device capacities are hard limits.
PREFERENCES = {"ff_pct": 35, "bram_pct": 25, "dsp_pct": 25, "conv23_util": 0.8}
LUT_BUDGETS = (12, 20, 25, 30, 35)  # % of device LUTs
LUT_CASES = {"nominal": (1, 1), "pe_x0.7": (0.7, 1), "pe_x1.5": (1.5, 1), "other_x2": (1, 2)}  # (PE, other)


def lut_pct(row, case="nominal"):
    pe, other = LUT_CASES[case]
    return 100 * (pe * row["lut_pe_total"] + other * (row["lut"] - row["lut_pe_total"])) / DEVICE["lut"]


def preferred(row):
    """Within every preference except the LUT budget."""
    return (all(row[k] <= PREFERENCES[k] for k in ("ff_pct", "bram_pct", "dsp_pct"))
            and row["conv23_util"] >= PREFERENCES["conv23_util"])


def feasible(row):
    return (row["lut"] <= DEVICE["lut"] and row["ff"] <= DEVICE["ff"] and row["bram36"] <= DEVICE["bram36"]
            and row["dsp"] <= DEVICE["dsp"] and row["lutram"] <= DEVICE["lutram_luts"])


def within_targets(row):
    return preferred(row) and row["lut_pct"] <= LUT_BUDGETS[-1]


def footprint(row):
    """Largest percentage of any device resource: one area figure for LUT- and DSP-based designs."""
    return max(row[k] for k in ("lut_pct", "ff_pct", "bram_pct", "dsp_pct"))


def finalists(rows):
    """Up to three designs to synthesise, as {name: role}, and the Pareto front they come from.

    Only designs within every design target compete. `performance` has the fewest cycles, `balanced` the lowest
    cycles x footprint of the others (a fallback if the first misses timing), and `challenger` is the best balanced design of a dataflow not chosen yet: it tests
    whether the preferred dataflow depends on the resource estimates."""
    front = pareto([{**r, "footprint": footprint(r)} for r in rows if within_targets(r)], ("cycles", "footprint", "energy"))
    if not front:
        return {}, []
    cost = lambda r: (r["cycles"] * r["footprint"], r["energy"])
    chosen = {"performance": min(front, key=lambda r: (r["cycles"], *cost(r)))}
    if rest := [r for r in front if r is not chosen["performance"]]:
        chosen["balanced"] = min(rest, key=cost)
    used = {r["dataflow"] for r in chosen.values()}
    if others := [r for r in front if r["dataflow"] not in used]:
        chosen["challenger"] = min(others, key=cost)
    return {r["name"]: role for role, r in chosen.items()}, front


def pareto(rows, keys):
    """Non-dominated subset (minimise every key)."""
    front = []
    for r in sorted(rows, key=lambda r: tuple(r[k] for k in keys)):
        if not any(all(f[k] <= r[k] for k in keys) for f in front):
            front.append(r)
    return front


SPACE = {
    # Rows host output channels (and P folds); values cover divisors of 16/32/64 and 3x multiples.
    "rows": [4, 6, 8, 10, 12, 16, 20, 24, 32, 48, 64],
    # Columns host output pixels in OS and RS (8/16/32 are the feature-map widths) and C/S/R in WS and IS.
    "cols": [4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128],
    # Lanes reduce C (and S/R in crs mode): 3/9 fit 3x3 kernels and Conv1's C=3; 4/8/16 fit C=16/32/1024.
    "lanes": [1, 2, 3, 4, 6, 8, 9, 12, 16],
    "lane_mode": ["c", "crs"],
    "conv1": ["wide", "nibble"],
    "dataflow": ["os", "ws", "is", "rs"],
    "mult": ["lut", "dsp1", "dsp2", "dsp4"],
    "slots": [1, 2, 4, 8, 16],  # OS only
    "wbits": [32, 64, 128, 256, 512, 1024, 2048],
    "drain": ["one", "row", "row2", "row4"],
    "overlap": [False, True],
    "wstore": ["bram", "lutram"],
    "banks": ["exact", "pow2"],
}
PRIMARY = ("rows", "cols", "lanes", "lane_mode", "conv1", "dataflow", "mult")
SHAPE = PRIMARY[:-1]  # what the shortlist ranks; the multiplier is an implementation choice per budget
OBJECTIVES = ("cycles", "lut", "dsp", "energy")
WIDE_PORT = 4096  # evaluated only to test whether the 2,048-bit limit hides better designs
PER_DATAFLOW = 4  # shortlisted shapes per dataflow


def valid_primary(b):
    if b["lanes"] == 1 and b["lane_mode"] == "crs":
        return False
    if b["mult"] in ("lut", "dsp1"):
        return True
    if b["conv1"] != "nibble":  # packing needs 4-bit operands
        return False
    convs = ("conv1", "conv2", "conv3")
    if b["mult"] == "dsp2":  # one shared operand: ws rows share inputs (M), is rows share weights (P, Q)
        if b["dataflow"] not in ("ws", "is"):
            return False
        axis = [chain_map(b["dataflow"], b["rows"], b["cols"], b["lanes"], b["lane_mode"], "dsp2", n)["Y"] for n in convs]
        return all((y["M"] if b["dataflow"] == "ws" else y["P"] * y["Q"]) % 2 == 0 for y in axis)
    if b["dataflow"] in ("ws", "is"):  # both pairs lie on the rows
        axis = [shared_rows(b["dataflow"], b["rows"], "dsp4", n) for n in convs]
        return b["rows"] >= 4 and all(y["M"] % 2 == 0 and y["P"] * y.get("Q", 1) % 2 == 0 for y in axis)
    # Four products need PE pairs that share inputs (channels M) and pairs that share weights (pixels).
    if b["rows"] % 2 or b["cols"] % 2:
        return False
    if b["dataflow"] == "os":
        return all(conv_spatial(b["rows"], b["cols"], n)["rm"] % 2 == 0 for n in convs)
    if b["dataflow"] == "rs":
        maps = [chain_map("rs", b["rows"], b["cols"], b["lanes"], b["lane_mode"], "dsp4", n) for n in convs]
        return all(m["X"]["P"] % 2 == 0 and (m["X"]["M"] * m["Y"]["M"]) % 2 == 0 for m in maps)
    return False


def config_of(row):
    return {k: row[k] for k in SPACE}


def screen_group(base):
    """Evaluate all secondary options of one primary point.

    Returns counts, the nominal Pareto front, the best preferred configuration for every (objective,
    multiplier family, LUT case, LUT budget), selected without prior nominal pruning, and the fewest cycles
    per family and budget once a double-width weight port is allowed as well (not a candidate)."""
    counts = {"total": 0, "over_capacity": 0, "over_preference": 0}
    group, best, wide = [], {}, {}
    slots = SPACE["slots"] if base["dataflow"] == "os" else [1]
    for s, w, d, o in itertools.product(slots, (*SPACE["wbits"], WIDE_PORT), SPACE["drain"], SPACE["overlap"]):
        cfg = {**base, "slots": s, "wbits": w, "drain": d, "overlap": o, "wstore": "bram", "banks": "exact"}
        r = evaluate(cfg)
        for store, banks in itertools.product(SPACE["wstore"], SPACE["banks"]):
            if w == WIDE_PORT:
                c = {**cfg, "wstore": store, "banks": banks}
                row = flat({**r, "cfg": c, "res": resources(c, r["perfs"])})
                if feasible(row) and within_targets(row):
                    for budget in (b for b in LUT_BUDGETS if row["lut_pct"] <= b):
                        for family in ("lut", "any") if base["mult"] == "lut" else ("any",):
                            wide[family, budget] = min(wide.get((family, budget), math.inf), row["cycles"])
                continue
            counts["total"] += 1
            c = {**cfg, "wstore": store, "banks": banks}
            row = flat({**r, "cfg": c, "res": resources(c, r["perfs"])})
            if not feasible(row):
                counts["over_capacity"] += 1
                continue
            row["preferred"] = within_targets(row)
            group.append(row)
            if not preferred(row):
                counts["over_preference"] += 1
                continue
            for case in LUT_CASES:
                pct = lut_pct(row, case)
                for budget in LUT_BUDGETS:
                    if pct > budget:
                        continue
                    for family in ("lut", "any") if base["mult"] == "lut" else ("any",):
                        for objective, score in (("cycles", row["cycles"]), ("edp", row["cycles"] * row["energy"])):
                            key = (objective, family, case, budget)
                            rank = (score, pct, row["dsp"], row["energy"])
                            if key not in best or rank < best[key][0]:
                                best[key] = (rank, row)
    front = pareto(group, OBJECTIVES)
    return counts, front, {k: v[1] for k, v in best.items()}, wide


def score(scenario, row):
    return row["cycles"] * (row["energy"] if scenario[0] == "edp" else 1)


def cover(best_by_shape, count):
    """The fastest shape within the design targets, then a greedy cover of the (objective, family, case, budget) scenarios by shapes within 5% of the best.

    Each step adds the shape that is near-fastest in the most scenarios not yet covered, then (once all
    are covered) the shape near-fastest in the most scenarios overall; ties go to the lower energy."""
    scenarios = {k for b in best_by_shape.values() for k in b}
    fastest = {k: min(score(k, b[k]) for b in best_by_shape.values() if k in b) for k in scenarios}
    near = {shape: {k for k in b if score(k, b[k]) <= 1.05 * fastest[k]} for shape, b in best_by_shape.items()}

    def rank(shape):
        rows = best_by_shape[shape].values()
        return (len(near[shape] & open_), len(near[shape]), -sum(r["energy"] for r in rows) / len(rows))

    target = ("cycles", "any", "nominal", LUT_BUDGETS[-1])
    fast = [s for s, b in best_by_shape.items() if target in b]
    picks = [min(fast, key=lambda s: (best_by_shape[s][target]["cycles"], best_by_shape[s][target]["energy"]))] if fast else []
    open_ = set(scenarios).difference(*(near[s] for s in picks))
    while len(picks) < count and (pool := [s for s in near if s not in picks and near[s]]):
        picks.append(max(pool, key=rank))
        open_ -= near[picks[-1]]
    return picks, near, fastest


def select_shortlist(best_by_shape):
    """The same number of shapes for every dataflow, each chosen against its own dataflow's best."""
    out, fastest = {}, {}
    for df in SPACE["dataflow"]:
        shapes = {s: b for s, b in best_by_shape.items() if s[SHAPE.index("dataflow")] == df}
        picks, near, best = cover(shapes, PER_DATAFLOW)
        fastest[df] = {"/".join(map(str, k)): best[k] for k in sorted(best)}
        for shape in picks:
            configs = [json.dumps(config_of(shapes[shape][k]), sort_keys=True) for k in sorted(near[shape])]
            cfg = json.loads(max(sorted(set(configs)), key=configs.count))  # the most frequent winning variant
            if shape == picks[0]:
                cfg = config_of(shapes[shape]["cycles", "any", "nominal", LUT_BUDGETS[-1]])
            out[name_of(cfg)] = {"config": cfg, "near_best_in": len(near[shape]), "scenarios": len(best)}
    return out, fastest


def name_of(c):
    return (f"{c['dataflow']}{c['rows']}x{c['cols']}l{c['lanes']}{c['lane_mode'] if c['lanes'] > 1 else ''}"
            + ("w" if c["conv1"] == "wide" else ""))


REFERENCES = {
    "ref8x8": ({"rows": 8, "cols": 8, "lanes": 1, "lane_mode": "c", "slots": 8, "wbits": 64, "drain": "row", "overlap": True,
                    "conv1": "nibble"}, "Milestone 1 array and port width, with an overlapped 8-output/cycle drain"),
    "sq16x16": ({"rows": 16, "cols": 16, "lanes": 1, "lane_mode": "c", "slots": 4, "wbits": 256, "drain": "row4", "overlap": True,
                     "conv1": "wide"}, "conventional 16x16 single-lane array (fastest variant of the first screen)"),
}


def screen(out, jobs):
    out.mkdir(parents=True, exist_ok=True)
    bases = [dict(zip(PRIMARY, v)) for v in itertools.product(*(SPACE[k] for k in PRIMARY))]
    bases = [b for b in bases if valid_primary(b)]
    counts, by_dataflow, fronts, best_by_shape, wide = {}, {}, [], {}, {}
    with multiprocessing.Pool(jobs) as pool:
        for base, (c, front, best, wide_best) in zip(bases, pool.imap(screen_group, bases, chunksize=8), strict=True):
            by_dataflow[base["dataflow"]] = by_dataflow.get(base["dataflow"], 0) + c["total"]
            for k, v in c.items():
                counts[k] = counts.get(k, 0) + v
            fronts = pareto(fronts + front, OBJECTIVES) if len(fronts) > 20_000 else fronts + front
            for key, cycles in wide_best.items():
                key = (base["dataflow"], *key)
                wide[key] = min(wide.get(key, math.inf), cycles)
            for key, row in best.items():
                slot = best_by_shape.setdefault(tuple(row[k] for k in SHAPE), {})
                if key not in slot or score(key, row) < score(key, slot[key]):
                    slot[key] = row
    front = pareto(fronts, OBJECTIVES)
    counts["total_by_dataflow"] = by_dataflow
    counts["pareto"] = len(front)
    counts["pareto_preferred"] = sum(r["preferred"] for r in front)
    shortlist, fastest = select_shortlist(best_by_shape)
    for name, (cfg, why) in REFERENCES.items():
        shortlist[name] = {"config": {**DEFAULTS, **cfg}, "reference": why}
    (out / "shortlist.json").write_text(json.dumps(shortlist, indent=2) + "\n")
    with (out / "pareto.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(front[0]))
        writer.writeheader()
        writer.writerows(sorted(front, key=lambda r: (r["cycles"], r["lut"])))
    (out / "counts.json").write_text(json.dumps(
        {"space": SPACE, "preferences": PREFERENCES, "lut_budgets": LUT_BUDGETS, "lut_cases": LUT_CASES,
         "clock_mhz": CLOCK_MHZ, "model_version": MODEL_VERSION, **counts, "best_score": fastest,
         "weight_port_check": {"/".join(map(str, k)): {"cycles_up_to_2048": fastest[k[0]].get(f"cycles/{k[1]}/nominal/{k[2]}"),
                                                       f"cycles_{WIDE_PORT}": wide[k]} for k in sorted(wide)}}, indent=2) + "\n")
    print(json.dumps(counts, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("screen", help="enumerate and prune the design space")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--jobs", type=int, default=4)
    e = sub.add_parser("eval", help="evaluate one configuration given as JSON")
    e.add_argument("config")
    args = parser.parse_args()
    if args.cmd == "screen":
        screen(args.out, args.jobs)
    else:
        r = evaluate(json.loads(args.config))
        print(json.dumps({**flat(r), "per_layer": {n: {k: v for k, v in p.items() if k != "mapping"}
                                                   | {"mapping": p["mapping"]} for n, p in r["perfs"].items()},
                          "resources": r["res"]}, indent=1))


if __name__ == "__main__":
    main()
