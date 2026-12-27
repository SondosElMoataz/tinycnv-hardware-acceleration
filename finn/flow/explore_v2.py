"""Search FINN foldings that compete with a measured RTL design. No Xilinx tools needed.

    python finn/flow/explore_v2.py --estimate build/finn/base/estimate --output results/finn/estimates

The reference is an argument, so the search can be repeated against another post-route RTL result. Only the
configurations named in CANDIDATES are written.

explore.py takes the cheapest layer by share of the device. This search minimizes LUTs, the resource that runs out
first, within the BRAM and DSPs of the reference; it places every weight memory in LUTs or block RAM, counts width
converters, and spends remaining LUTs on the fully connected layers, which delay a single image without limiting
throughput. All figures are ANALYTICAL ESTIMATES. FIFOs and FINN's HLS pools are not included.
"""

import argparse
import csv
import itertools
import json
import math
import multiprocessing
import warnings
from pathlib import Path

from explore import SPECIALIZE, base_model, divisors, fold, folding_config, matrix_unit
from finn.analysis.fpgadataflow.dataflow_performance import dataflow_performance
from finn.transformation.fpgadataflow.annotate_cycles import AnnotateCycles
from finn.transformation.general import ApplyConfig
from qonnx.custom_op.registry import getCustomOp

from build import ROOT, pins

# Every interval the convolutions can produce from the 1,158-cycle floor of the Conv1 padding upwards
TARGETS = [1158, 1536, 2048, 2304, 3072, 4096, 4608]
CLOCKS = [5.0, 4.0, 3.7, 3.33]
LATENCY_STEPS = [0.05, 0.10]  # LUTs spent on lower latency, relative to the smallest design
FILL = 0.95  # share of the reference's LUTs that the "fill" design may use
# Name: cycles between images, goal, clock in ns
CANDIDATES = {
    "v2_resources_latency": (3072, "fill", 4.0),
    "v2_resources_fast": (2304, "smallest", 4.0),
    "v2_throughput_equal": (1158, "latency_5%", 3.7),
    "v2_throughput_narrow_latency": (1536, "latency_5%", 3.7),
}
EARLIER = ("v2_resources", "v2_throughput", "v2_throughput_narrow")
PIPELINE = 10  # assumed register stages per node


def converter(in_width, out_width):
    """LUTs of FINN's stream width converter (streamingdatawidthconverter.py)."""
    common = math.lcm(in_width, out_width)
    luts = 0
    if in_width != common:
        luts += common + math.ceil(math.log2(common / in_width))
    if out_width != common:
        luts += out_width + math.ceil(math.log2(common / out_width))
    return luts


def block_rams(width, depth):
    """18 Kb halves of a weight memory; a block RAM is at most 36 bits wide per half."""
    ratio = next(w for d, w in ((512, 36), (1024, 18), (2048, 9), (4096, 4), (8192, 2), (16384, 1)) if depth <= d)
    return math.ceil(width / ratio)


def layer_options(model, node, part, target):
    """Pareto set of one layer: PE, SIMD, memory style, cycles and cost including its width converters."""
    inst = getCustomOp(node)
    options = []
    for pe, simd in itertools.product(divisors(inst.get_nodeattr("MH")), divisors(inst.get_nodeattr("MW"))):
        inst.set_nodeattr("PE", pe)
        inst.set_nodeattr("SIMD", simd)
        cycles, depth = inst.get_exp_cycles(), inst.calc_wmem()
        if cycles > target:
            continue
        for style in ("distributed", "block"):
            if depth > 64 and style == "distributed" or depth == 1 and style == "block":
                continue
            options.append({"pe": pe, "simd": simd, "style": style, "cycles": cycles, **matrix_cost(model, node, depth, style)})
    keys = ("lut", "bram", "dsp", "cycles")
    return [o for o in options if not any(all(p[k] <= o[k] for k in keys) and any(p[k] < o[k] for k in keys) for p in options)]


def latency(model):
    """Rough cycles from the first input to the last logit of one image, with FIFOs that never block."""
    done = None  # completion time per pixel, in raster order
    for node in model.graph.node:
        inst, kind = getCustomOp(node), node.op_type
        cycles = inst.get_exp_cycles()
        if kind.startswith("FMPadding"):
            height, width = inst.get_nodeattr("ImgDim")
            source = [(r - 1) * width + c - 1 if 1 <= r <= height and 1 <= c <= width else None for r in range(height + 2) for c in range(width + 2)]
        elif kind.startswith("ConvolutionInputGenerator"):
            (_, width), (rows, cols) = inst.get_nodeattr("IFMDim"), inst.get_nodeattr("OFMDim")
            kernel, stride = inst.get_nodeattr("ConvKernelDim")[0], inst.get_nodeattr("Stride")[0]
            source = [(r * stride + kernel - 1) * width + c * stride + kernel - 1 for r in range(rows) for c in range(cols)]
            if inst.get_nodeattr("parallel_window"):
                cycles = rows * cols * inst.get_nodeattr("IFMChannels") // inst.get_nodeattr("SIMD")
        else:
            count = math.prod(inst.get_nodeattr("numInputVectors")) if "numInputVectors" in inst.get_nodeattr_types() else len(done)
            source = [(i + 1) * len(done) // count - 1 for i in range(count)] if done else range(count)
        step = cycles / len(source)
        # A matrix unit computes its first output while the inputs arrive.
        overlap = inst.get_nodeattr("MW") // inst.get_nodeattr("SIMD") if kind.startswith("MVAU") else 0
        if done is None:  # the first padding unit reads an unlimited input
            done = [0] * (max(i for i in source if i is not None) + 1)
        now, times = 0, []
        for i in source:
            ready = 0 if i is None else done[i]
            now = max(max(now, ready - overlap) + step, ready)
            times.append(now)
        done = [t + PIPELINE for t in times]
    return round(done[-1])


def matrix_cost(model, node, depth, style):
    """LUTs, 18 Kb block RAMs, DSPs and weight stream bytes of a matrix unit with its width converters."""
    inst = getCustomOp(node)
    a, w, s = (model.get_tensor_datatype(t).bitwidth() for t in (node.input[0], node.input[1], node.output[0]))
    pe, simd = inst.get_nodeattr("PE"), inst.get_nodeattr("SIMD")
    dsp, lut = matrix_unit(pe, simd, a, w, s, depth if style == "distributed" else 0)
    lut += converter(getCustomOp(model.find_producer(node.input[0])).get_outstream_width(), simd * a)
    after = model.find_consumer(node.output[0])
    lut += converter(pe * s, getCustomOp(after).get_instream_width()) if after else 0
    return {"lut": lut, "bram": block_rams(pe * simd * w, depth) if style == "block" else 0, "dsp": dsp, "bytes": math.ceil(pe * simd * w / 8)}


def other_cost(model, part):
    """Resources of all other nodes and the converters between them."""
    total = {"lut": 0, "bram": 0, "dsp": 0}
    for node in model.graph.node:
        if node.op_type.startswith("MVAU"):
            continue
        estimate = getCustomOp(node).node_res_estimation(part)
        for key, name in (("lut", "LUT"), ("bram", "BRAM_18K"), ("dsp", "DSP")):
            total[key] += float(estimate.get(name, 0))
        after = model.find_consumer(node.output[0])
        if after is not None and not after.op_type.startswith("MVAU"):
            total["lut"] += converter(getCustomOp(node).get_outstream_width(), getCustomOp(after).get_instream_width())
    return total


def describe(model, part):
    """Row of a folded model, whichever search produced it."""
    model = model.transform(AnnotateCycles())
    total, widest, layers = other_cost(model, part), 0, {}
    for name, node in zip(("conv1", "conv2", "conv3", "fc1", "fc2"), (n for n in model.graph.node if n.op_type.startswith("MVAU"))):
        inst = getCustomOp(node)
        depth, style = inst.calc_wmem(), inst.get_nodeattr("ram_style")
        style = style if style != "auto" else "block"
        cost = matrix_cost(model, node, depth, style)
        total = {key: total[key] + cost[key] for key in total}
        widest = max(widest, cost["bytes"])
        layers[name] = f"{inst.get_nodeattr('PE')}x{inst.get_nodeattr('SIMD')} {'BRAM' if style == 'block' else 'LUT'}"
    return {"initiation_interval": model.analysis(dataflow_performance)["max_cycles"], "latency_cycles": latency(model), **layers,
            "lut": round(total["lut"]), "bram36": total["bram"] / 2, "dsp": round(total["dsp"]), "widest_stream_bytes": widest}


def compare(row, clock_ns, reference):
    """A design at a clock, relative to the reference."""
    fps = 1e9 / clock_ns / row["initiation_interval"]
    image_ns = reference["interval_cycles"] * reference["clock_ns"]
    return {**row, "clock_ns": clock_ns, "fps": round(fps), "latency_us": round(row["latency_cycles"] * clock_ns / 1000, 2),
            "relative_to_reference": {"throughput": round(fps * image_ns / 1e9, 3), "latency": round(row["latency_cycles"] * clock_ns / reference["latency_cycles"] / reference["clock_ns"], 2),
                                      **{key: round(row[key] / reference[key], 2) for key in ("lut", "bram36", "dsp")}}}


def earlier(job):
    """A committed configuration under the accounting of this search."""
    warnings.filterwarnings("ignore")
    estimate, part, name = job
    model = base_model(estimate, part, "dsp").transform(ApplyConfig(str(ROOT / "finn/configs" / name / "folding.json")))
    return describe(model, part)


def search(job):
    """Best designs at one interval: rows with their folding configurations."""
    warnings.filterwarnings("ignore")
    estimate, part, target, budget = job
    model = fold(base_model(estimate, part, "dsp"), part, "dsp", target)
    compute = [n for n in model.graph.node if n.op_type.startswith("MVAU")]
    fixed = other_cost(model, part)
    designs = []
    for choice in itertools.product(*(layer_options(model, n, part, target) for n in compute)):
        bram, dsp = (fixed[k] + sum(o[k] for o in choice) for k in ("bram", "dsp"))
        if bram <= 2 * budget["bram36"] and dsp <= budget["dsp"]:
            designs.append((fixed["lut"] + sum(o["lut"] for o in choice), dsp, bram, choice))
    if not designs:
        return []
    smallest = min(d[0] for d in designs)
    limits = {"smallest": smallest, **{f"latency_{step:.0%}": smallest * (1 + step) for step in LATENCY_STEPS}}
    if smallest <= FILL * budget["lut"]:
        limits["fill"] = FILL * budget["lut"]
    found = []
    for goal, limit in limits.items():
        # FC1 and FC2 start on whole vectors, so their cycles add directly to the latency of one image.
        choice = min((d for d in designs if d[0] <= limit), key=lambda d: (sum(o["cycles"] for o in d[3][3:]), *d[:3]))[3]
        for node, option in zip(compute, choice):
            inst = getCustomOp(node)
            inst.set_nodeattr("PE", option["pe"])
            inst.set_nodeattr("SIMD", option["simd"])
            inst.set_nodeattr("ram_style", option["style"])
        config = folding_config(model)
        for node, option in zip(compute, choice):
            config[node.name]["ram_style"] = option["style"]
        found.append(({"target": target, "goal": goal, **describe(model, part)}, config))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--estimate", type=Path, required=True, help="Completed estimate build")
    parser.add_argument("--reference", type=Path, default=ROOT / "results/rtl_v2/4ns/results.json", help="Post-route results of the RTL design to match")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--configs", type=Path, default=ROOT / "finn/configs")
    args = parser.parse_args()
    measured = json.loads(args.reference.read_text())
    used = {name: value["used"] for name, value in measured["utilization"].items()}
    simulated, part = measured["simulation"], pins()["FPGA_PART"]
    reference = {"clock_ns": 1000 / measured["clock_mhz"], "interval_cycles": simulated["interval_cycles"], "latency_cycles": simulated["first_pixel_to_logits_cycles"],
                 "lut": used["CLB LUTs"], "bram36": used["Block RAM Tile"], "dsp": used["DSPs"]}
    with multiprocessing.Pool(4) as pool:
        before = pool.map_async(earlier, [(args.estimate, part, name) for name in EARLIER], chunksize=1)
        found = [item for result in pool.map(search, [(args.estimate, part, target, reference) for target in TARGETS], chunksize=1) for item in result]
        before = dict(zip(EARLIER, before.get()))

    args.output.mkdir(parents=True, exist_ok=True)
    rows = []
    for row, _ in found:
        extra = {"clock_ns_for_equal_throughput": round(reference["interval_cycles"] * reference["clock_ns"] / row["initiation_interval"], 2)}
        extra.update({f"fps_at_{clock}ns": round(1e9 / clock / row["initiation_interval"]) for clock in CLOCKS})
        rows.append({"evidence": "analytical_estimate", **row, **extra})
    with (args.output / "v2_search.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    points = {(row["target"], row["goal"]): (row, config) for row, config in found}
    designs = {name: compare(row, reference["clock_ns"], reference) for name, row in before.items()}
    for name, (target, goal, clock_ns) in CANDIDATES.items():
        if (target, goal) not in points:
            print(f"{name}: no design at {target} cycles within the reference")
            continue
        row, config = points[target, goal]
        designs[name] = compare(row, clock_ns, reference)
        directory = args.configs / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "folding.json").write_text(json.dumps(config, indent=2) + "\n")
        (directory / "specialize.json").write_text(json.dumps(SPECIALIZE["dsp"], indent=2) + "\n")
        (directory / "clock_ns").write_text(f"{clock_ns}\n")
    (args.output / "v2_candidates.json").write_text(json.dumps({"evidence": "analytical_estimate", "reference": reference, "designs": designs}, indent=2) + "\n")


if __name__ == "__main__":
    main()
