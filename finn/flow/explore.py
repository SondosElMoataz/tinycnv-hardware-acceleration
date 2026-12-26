"""Explore PE/SIMD foldings of TinyCNV with FINN's analytical estimators. No Xilinx tools needed.

    python finn/flow/explore.py --estimate build/finn/base/estimate --output results/finn/estimates

For each initiation-interval target and multiplier type, every compute layer gets its cheapest PE x SIMD
pair that meets the target; FINN's SetFolding sizes the other nodes, except that each pool is sized
together with the window generator feeding it. All figures are ANALYTICAL ESTIMATES. FIFOs, width converters and
FINN's HLS pools are not included.

Two corrections to FINN's estimators, both read from finn-rtllib/mvu/mvu.sv and memstream.sv: a DSP packs
three products, not four, when inputs have 8 bits (Conv1); and the RTL matrix unit, for which FINN reports
no LUTs, adds outside the DSPs. The LUT correction is a rough model that no synthesis has confirmed.
"""

import argparse
import csv
import json
import math
import multiprocessing
import warnings
from pathlib import Path

from finn.analysis.fpgadataflow.dataflow_performance import dataflow_performance
from finn.analysis.fpgadataflow.res_estimation import res_estimation
from finn.transformation.fpgadataflow.annotate_cycles import AnnotateCycles
from finn.transformation.fpgadataflow.minimize_accumulator_width import (
    MinimizeAccumulatorWidth,
)
from finn.transformation.fpgadataflow.minimize_weight_bit_width import (
    MinimizeWeightBitWidth,
)
from finn.transformation.fpgadataflow.set_folding import SetFolding
from finn.transformation.fpgadataflow.specialize_layers import SpecializeLayers
from finn.transformation.general import ApplyConfig
from finn.transformation.streamline.round_thresholds import RoundAndClipThresholds
from qonnx.core.modelwrapper import ModelWrapper
from qonnx.custom_op.registry import getCustomOp
from qonnx.transformation.general import GiveUniqueNodeNames
from qonnx.transformation.infer_datatypes import InferDataTypes

from build import ROOT, pins

# Device totals of xczu9eg (DS891); BRAM in 18 Kb halves
DEVICE = {"LUT": 274080, "BRAM_18K": 1824, "DSP": 2520}
# The Conv1 padding and window units take 34 x 34 pixels one by one, so nothing is faster than 1,158 cycles.
TARGETS = [294912, 147456, 73728, 36864, 18432, 9216, 4608, 3072, 2304, 2048, 1536, 1158, 1024]
SHALLOW = 64  # words; weight memories up to this depth go to LUTs instead of mostly empty block RAMs
MAX_STREAM_BYTES = 512  # AXI4-Stream limit documented for AMD's IP (PG085)
# FINN's RTL MVAU maps multipliers to DSPs; only the HLS MVAU can use LUTs.
SPECIALIZE = {
    "dsp": {"Defaults": {}},
    "lut": {"Defaults": {"preferred_impl_style": ["hls", ["MVAU"]]}},
}
FOLDING_ATTRIBUTES = ("PE", "SIMD", "parallel_window", "resType", "ram_style")


def divisors(n):
    return [d for d in range(1, n + 1) if n % d == 0]


def footprint(resources):
    """Sum of device fractions, to compare LUT-, BRAM- and DSP-based choices."""
    return sum(resources[key] / total for key, total in DEVICE.items())


def corrected(model, node, part):
    """FINN's estimate of a node, with matrix_unit in place of its figures for the RTL matrix unit."""
    inst = getCustomOp(node)
    resources = {key: float(value) for key, value in inst.node_res_estimation(part).items() if key in DEVICE}
    if node.op_type == "MVAU_rtl":
        bits = [model.get_tensor_datatype(t).bitwidth() for t in (node.input[0], node.input[1], node.output[0])]
        depth = inst.calc_wmem() if inst.get_nodeattr("ram_style") == "distributed" else 0
        resources["DSP"], luts = matrix_unit(inst.get_nodeattr("PE"), inst.get_nodeattr("SIMD"), *bits, depth)
        resources["LUT"] += luts
    return resources


def cheapest_folding(model, node, part, target):
    """Set the cheapest PE x SIMD that needs at most `target` cycles; False if none does."""
    inst = getCustomOp(node)
    best = None
    for pe in divisors(inst.get_nodeattr("MH")):
        for simd in divisors(inst.get_nodeattr("MW")):
            inst.set_nodeattr("PE", pe)
            inst.set_nodeattr("SIMD", simd)
            if inst.get_exp_cycles() > target:
                continue
            inst.set_nodeattr("ram_style", "distributed" if inst.calc_wmem() <= SHALLOW else "auto")
            cost = footprint(corrected(model, node, part))
            key = (cost, pe * simd, pe)
            if best is None or key < best[0]:
                best = (key, pe, simd, inst.get_nodeattr("ram_style"))
    if best is None:
        return False
    inst.set_nodeattr("PE", best[1])
    inst.set_nodeattr("SIMD", best[2])
    inst.set_nodeattr("ram_style", best[3])
    return True


def adder_tree(leaves, width):
    """LUTs of a binary adder tree, one per result bit."""
    luts = 0
    while leaves > 1:
        width += 1
        luts += leaves // 2 * width
        leaves = (leaves + 1) // 2
    return luts


def matrix_unit(pe, simd, act_bits, weight_bits, sum_bits, depth):
    """DSPs and LUTs of FINN's RTL matrix unit on a DSP48E2 with its weight memory."""
    lane = weight_bits + act_bits - 1
    lanes = 1 + (27 - 1 - weight_bits) // lane  # products per DSP on the 27-bit port
    dsps = math.ceil(pe / lanes) * simd
    top = math.ceil(pe / lanes)  # the highest product of a DSP keeps the full sum width
    luts = (pe - top) * adder_tree(simd, lane) + top * adder_tree(simd, sum_bits)
    luts += pe * (adder_tree(simd, 2) + 5 * simd + 2 * sum_bits)  # carries between products, final sum
    width = pe * simd * weight_bits
    luts += width  # output buffer of the weight stream
    if 1 < depth <= SHALLOW:
        luts += 8 * math.ceil(width / (14 if depth <= 32 else 7))  # RAM32M16, RAM64M8
    return dsps, luts


def fold_pool(model, pool, target):
    """SetFolding checks only the pool, but its window generator shares the PE count and is slower."""
    inst, window = getCustomOp(pool), getCustomOp(model.find_producer(pool.input[0]))
    for pe in divisors(inst.get_nodeattr("Channels")):
        inst.set_nodeattr("PE", pe)
        window.set_nodeattr("SIMD", pe)
        if max(inst.get_exp_cycles(), window.get_exp_cycles()) <= target:
            return True
    return False


def fold(base, part, multiplier, target):
    """Folded model, or None if a node cannot reach the target."""
    # SetFolding stops below its target, while a layer that takes exactly `target` cycles is fine here.
    model = base.transform(SetFolding(target + 1, mvau_wwidth_max=10000, two_pass_relaxation=False))
    for node in model.graph.node:
        if node.op_type.startswith("Pool") and not fold_pool(model, node, target):
            return None
        if node.op_type.startswith("MVAU"):
            if multiplier == "lut":
                getCustomOp(node).set_nodeattr("resType", "lut")
            if not cheapest_folding(model, node, part, target):
                return None
    model = model.transform(GiveUniqueNodeNames()).transform(AnnotateCycles())
    return model if model.analysis(dataflow_performance)["max_cycles"] <= target else None


def folding_config(model):
    config = {"Defaults": {}}
    for node in model.graph.node:
        inst = getCustomOp(node)
        known = inst.get_nodeattr_types()
        config[node.name] = {a: inst.get_nodeattr(a) for a in FOLDING_ATTRIBUTES if a in known}
        if not (node.op_type.startswith("MVAU") and config[node.name]["ram_style"] == "distributed"):
            config[node.name].pop("ram_style", None)  # FINN's default
    return config


def describe(model, part, clock_ns, multiplier, target):
    performance = model.analysis(dataflow_performance)
    layers = [corrected(model, node, part) for node in model.graph.node]
    total = {key: sum(layer[key] for layer in layers) for key in DEVICE}
    finn_lut = sum(layer["LUT"] for layer in model.analysis(lambda m: res_estimation(m, part)).values())
    ii = performance["max_cycles"]
    row = {"evidence": "analytical_estimate", "multiplier": multiplier, "target_cycles": target, "initiation_interval": ii, "bottleneck": performance["max_cycles_node_name"]}
    row["fps"] = round(1e9 / clock_ns / ii, 1)
    row["latency_upper_cycles"] = performance["critical_path_cycles"]
    compute = [getCustomOp(n) for n in model.graph.node if n.op_type.startswith("MVAU")]
    pairs = [(inst.get_nodeattr("PE"), inst.get_nodeattr("SIMD")) for inst in compute]
    row["macs_per_cycle"] = sum(pe * simd for pe, simd in pairs)
    row.update({f"{name}_pe_simd": f"{pe}x{simd}" for name, (pe, simd) in zip(("conv1", "conv2", "conv3", "fc1", "fc2"), pairs)})
    row.update(lut=round(total["LUT"]), bram36=total["BRAM_18K"] / 2, dsp=round(total["DSP"]), finn_lut=round(finn_lut))
    row["widest_stream_bytes"] = max(inst.get_instream_width_padded(1) // 8 for inst in compute)
    row["footprint_percent"] = round(100 * max(total[key] / DEVICE[key] for key in DEVICE), 2)
    return row


def within(row, limits):
    return all(row[key] <= limit for key, limit in limits.items())


def select_v2(rows, v2):
    """Partners of RTL V2, which computes in packed DSPs: `v2` holds its measured cycles between images and resources."""
    family = [r for r in rows if r["multiplier"] == "dsp"]
    narrow = [r for r in family if r["widest_stream_bytes"] <= MAX_STREAM_BYTES]
    budget = {key: v2[key] for key in ("lut", "bram36", "dsp")}
    chosen = {
        "v2_throughput": min(family, key=lambda r: abs(r["initiation_interval"] - v2["interval_cycles"])),
        "v2_throughput_narrow": min(narrow, key=lambda r: abs(r["initiation_interval"] - v2["interval_cycles"])),
        "v2_resources": min((r for r in family if within(r, budget)), key=lambda r: r["initiation_interval"], default=None),
    }
    out = {}
    for name, row in chosen.items():
        if row:
            interval_ns = row["initiation_interval"] * v2["clock_ns"]
            relative = {key: round(row[key] / v2[key], 2) for key in budget}
            relative["throughput"] = round(v2["interval_cycles"] / row["initiation_interval"], 2)
            out[name] = {**row, "clock_ns": v2["clock_ns"], "fps": round(1e9 / interval_ns, 1), "relative_to_rtl_v2": relative}
    return out


def select(rows, rtl):
    """Named partners of the baseline. `rtl` holds its measured cycles and resources."""
    budget = {"lut": rtl["luts"], "bram36": rtl["bram_tiles"], "dsp": rtl["dsps"]}
    chosen = {}
    for multiplier in SPECIALIZE:
        family = [r for r in rows if r["multiplier"] == multiplier]
        matching = [r for r in family if r["initiation_interval"] <= rtl["cycles"]]
        chosen[f"rtl_throughput_{multiplier}"] = min(matching, key=lambda r: (r["footprint_percent"], r["initiation_interval"]), default=None)
        fitting = [r for r in family if within(r, budget)]
        chosen[f"rtl_resources_{multiplier}"] = min(fitting, key=lambda r: r["initiation_interval"], default=None)
    return {name: row for name, row in chosen.items() if row}


def base_model(estimate, part, multiplier):
    model = ModelWrapper(str(estimate / "intermediate_models/step_create_dataflow_partition.onnx"))
    model = model.transform(GiveUniqueNodeNames()).transform(ApplyConfig(SPECIALIZE[multiplier])).transform(SpecializeLayers(part))
    steps = (GiveUniqueNodeNames(), InferDataTypes(), MinimizeWeightBitWidth(), MinimizeAccumulatorWidth(), InferDataTypes())
    for step in (*steps, RoundAndClipThresholds(), InferDataTypes(), MinimizeWeightBitWidth(), InferDataTypes()):
        model = model.transform(step)
    return model


def evaluate(job):
    """One design point: its table row and folding configuration, or None if out of reach."""
    warnings.filterwarnings("ignore")
    estimate, part, clock_ns, multiplier, target = job
    model = fold(base_model(estimate, part, multiplier), part, multiplier, target)
    if model is None:
        return None
    return describe(model, part, clock_ns, multiplier, target), folding_config(model)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--estimate", type=Path, required=True, help="Completed estimate build")
    parser.add_argument("--rtl", type=Path, default=ROOT / "results/rtl/gating0/results.json", help="Measured results of the baseline RTL")
    parser.add_argument("--rtl-v2", type=Path, default=ROOT / "results/rtl_v2/4ns/results.json", help="Measured results of RTL V2")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--configs", type=Path, default=ROOT / "finn/configs")
    args = parser.parse_args()
    part, clock_ns = pins()["FPGA_PART"], float(pins()["CLOCK_NS"])

    measured = json.loads(args.rtl.read_text())
    rtl = {"cycles": measured["cycles_per_image"]["mean"], **{k: v["used"] for k, v in measured["utilization"].items()}}

    measured = json.loads(args.rtl_v2.read_text())
    used = {name: value["used"] for name, value in measured["utilization"].items()}
    v2 = {"interval_cycles": measured["simulation"]["interval_cycles"], "latency_cycles": measured["simulation"]["first_pixel_to_logits_cycles"], "clock_ns": 1000 / measured["clock_mhz"],
          "lut": used["CLB LUTs"], "bram36": used["Block RAM Tile"], "dsp": used["DSPs"]}

    jobs = [(args.estimate, part, clock_ns, multiplier, target) for multiplier in SPECIALIZE for target in TARGETS]
    with multiprocessing.Pool(3) as pool:
        results = pool.map(evaluate, jobs, chunksize=1)
    for job, result in zip(jobs, results):
        if result is None:
            print(f"{job[3]} at {job[4]} cycles: not reachable")
    points = [result for result in results if result]
    rows = [row for row, _ in points]
    configs = {(row["multiplier"], row["target_cycles"]): config for row, config in points}

    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "folding.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    selected = {**select(rows, rtl), **select_v2(rows, v2)}
    for name, row in selected.items():
        directory = args.configs / name
        directory.mkdir(parents=True, exist_ok=True)
        config = configs[row["multiplier"], row["target_cycles"]]
        (directory / "folding.json").write_text(json.dumps(config, indent=2) + "\n")
        (directory / "specialize.json").write_text(json.dumps(SPECIALIZE[row["multiplier"]], indent=2) + "\n")
        if "clock_ns" in row:
            (directory / "clock_ns").write_text(f"{row['clock_ns']}\n")
    summary = {"evidence": "analytical_estimate", "rtl_reference": rtl, "rtl_v2_reference": v2, "clock_ns": clock_ns, "selected": selected}
    (args.output / "selected.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
