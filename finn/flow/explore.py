"""Explore PE/SIMD foldings of TinyCNV with FINN's analytical estimators. No Xilinx tools needed.

    python finn/flow/explore.py --estimate build/finn/base/estimate --output results/finn/estimates

For each initiation-interval target and multiplier type, every compute layer gets its cheapest PE x SIMD
pair that meets the target; FINN's SetFolding sizes the other nodes, except that each pool is sized
together with the window generator feeding it. All figures are ANALYTICAL ESTIMATES:
FIFOs are not included and FINN reports no LUTs for some HLS nodes, so resources are lower bounds.
"""

import argparse
import csv
import json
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
TARGETS = [294912, 147456, 73728, 36864, 18432, 9216, 4608, 2304, 1536, 1024]
# Milestone 2 design targets: 35% of LUTs, 25% of BRAM and DSP
DESIGN_BUDGET = {"lut": 95928, "bram36": 228, "dsp": 630}
# FINN's RTL MVAU maps multipliers to DSPs; only the HLS MVAU can use LUTs.
SPECIALIZE = {
    "dsp": {"Defaults": {}},
    "lut": {"Defaults": {"preferred_impl_style": ["hls", ["MVAU"]]}},
}
FOLDING_ATTRIBUTES = ("PE", "SIMD", "parallel_window", "resType")


def divisors(n):
    return [d for d in range(1, n + 1) if n % d == 0]


def footprint(resources):
    """Sum of device fractions, to compare LUT-, BRAM- and DSP-based choices."""
    return sum(resources[key] / total for key, total in DEVICE.items())


def cheapest_folding(node, part, target):
    """Set the cheapest PE x SIMD that needs at most `target` cycles; False if none does."""
    inst = getCustomOp(node)
    best = None
    for pe in divisors(inst.get_nodeattr("MH")):
        for simd in divisors(inst.get_nodeattr("MW")):
            inst.set_nodeattr("PE", pe)
            inst.set_nodeattr("SIMD", simd)
            if inst.get_exp_cycles() > target:
                continue
            cost = footprint(inst.node_res_estimation(part))
            key = (cost, pe * simd, pe)
            if best is None or key < best[0]:
                best = (key, pe, simd)
    if best is None:
        return False
    inst.set_nodeattr("PE", best[1])
    inst.set_nodeattr("SIMD", best[2])
    return True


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
            if not cheapest_folding(node, part, target):
                return None
    model = model.transform(GiveUniqueNodeNames()).transform(AnnotateCycles())
    return model if model.analysis(dataflow_performance)["max_cycles"] <= target else None


def folding_config(model):
    config = {"Defaults": {}}
    for node in model.graph.node:
        inst = getCustomOp(node)
        known = inst.get_nodeattr_types()
        config[node.name] = {a: inst.get_nodeattr(a) for a in FOLDING_ATTRIBUTES if a in known}
    return config


def describe(model, part, clock_ns, multiplier, target):
    performance = model.analysis(dataflow_performance)
    layers = model.analysis(lambda m: res_estimation(m, part))
    total = {key: sum(layer[key] for layer in layers.values()) for key in DEVICE}
    ii = performance["max_cycles"]
    row = {"evidence": "analytical_estimate", "multiplier": multiplier, "target_cycles": target, "initiation_interval": ii, "bottleneck": performance["max_cycles_node_name"]}
    row["fps"] = round(1e9 / clock_ns / ii, 1)
    row["latency_upper_cycles"] = performance["critical_path_cycles"]
    compute = [getCustomOp(n) for n in model.graph.node if n.op_type.startswith("MVAU")]
    pairs = [(inst.get_nodeattr("PE"), inst.get_nodeattr("SIMD")) for inst in compute]
    row["macs_per_cycle"] = sum(pe * simd for pe, simd in pairs)
    row.update({f"{name}_pe_simd": f"{pe}x{simd}" for name, (pe, simd) in zip(("conv1", "conv2", "conv3", "fc1", "fc2"), pairs)})
    row.update(lut=round(total["LUT"]), bram36=total["BRAM_18K"] / 2, dsp=round(total["DSP"]))
    row["footprint_percent"] = round(100 * max(total[key] / DEVICE[key] for key in DEVICE), 2)
    return row


def within(row, limits):
    return all(row[key] <= limit for key, limit in limits.items())


def select(rows, rtl):
    """Named operating points. `rtl` holds the measured custom-RTL cycles and resources."""
    budget = {"lut": rtl["luts"], "bram36": rtl["bram_tiles"], "dsp": rtl["dsps"]}
    chosen = {}
    for multiplier in SPECIALIZE:
        family = [r for r in rows if r["multiplier"] == multiplier]
        matching = [r for r in family if r["initiation_interval"] <= rtl["cycles"]]
        chosen[f"rtl_throughput_{multiplier}"] = min(matching, key=lambda r: (r["footprint_percent"], r["initiation_interval"]), default=None)
        fitting = [r for r in family if within(r, budget)]
        chosen[f"rtl_resources_{multiplier}"] = min(fitting, key=lambda r: r["initiation_interval"], default=None)
        fitting = [r for r in family if within(r, DESIGN_BUDGET)]
        chosen[f"design_budget_{multiplier}"] = min(fitting, key=lambda r: r["initiation_interval"], default=None)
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
    parser.add_argument("--rtl", type=Path, default=ROOT / "results/rtl/gating0/results.json", help="Measured custom RTL results that set the match points")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--configs", type=Path, default=ROOT / "finn/configs")
    args = parser.parse_args()
    part, clock_ns = pins()["FPGA_PART"], float(pins()["CLOCK_NS"])

    measured = json.loads(args.rtl.read_text())
    rtl = {"cycles": measured["cycles_per_image"]["mean"], **{k: v["used"] for k, v in measured["utilization"].items()}}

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
    selected = select(rows, rtl)
    for name, row in selected.items():
        directory = args.configs / name
        directory.mkdir(parents=True, exist_ok=True)
        config = configs[row["multiplier"], row["target_cycles"]]
        (directory / "folding.json").write_text(json.dumps(config, indent=2) + "\n")
        (directory / "specialize.json").write_text(json.dumps(SPECIALIZE[row["multiplier"]], indent=2) + "\n")
    summary = {"evidence": "analytical_estimate", "rtl_reference": rtl, "clock_ns": clock_ns, "selected": selected}
    (args.output / "selected.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
