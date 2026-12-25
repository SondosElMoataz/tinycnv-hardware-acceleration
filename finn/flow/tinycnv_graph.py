"""TinyCNV graph changes and correctness checks around FINN's streamlining.

Only NumPy, ONNX and QONNX are needed, so the checks also run outside the FINN container.
Reference values are the integer weights, thresholds and golden vectors of artifacts/seed42-v1/hw.
"""

import json
from pathlib import Path

import numpy as np
from onnx import helper
from qonnx.core.datatype import DataType

LAYERS = ["conv1", "conv2", "conv3", "fc1", "fc2"]
WEIGHT_SHAPES = {
    "conv1": (16, 3, 3, 3),
    "conv2": (32, 16, 3, 3),
    "conv3": (64, 32, 3, 3),
    "fc1": (64, 1024),
    "fc2": (10, 64),
}
# Shape and offset of each layer in <i>_expected.hex
TRACE = {"conv1": ((16, 32, 32), 0), "conv2": ((32, 16, 16), 16384), "conv3": ((64, 8, 8), 24576), "fc1": ((64,), 28672), "fc2": ((10,), 28736)}


def use_integer_input(model):
    """Replace the 8-bit input quantizer with a multiplication and make the graph input UINT8.

    For p in 0..255 the quantizer returns exactly scale * p, so it is only a scale. Streamlining
    then moves the scale into the Conv1 thresholds and no input scaling remains in hardware.
    """
    quant = model.graph.node[0]
    if quant.op_type != "Quant" or quant.input[0] != model.graph.input[0].name:
        raise ValueError("Expected the input quantizer as the first node")
    scale, zero_point, bits = (model.get_initializer(name) for name in quant.input[1:4])
    attributes = {a.name: helper.get_attribute_value(a) for a in quant.attribute}
    if not np.isclose(scale, 1 / 255, rtol=1e-6) or zero_point != 0 or bits != 8 or attributes["signed"] or attributes["narrow"]:
        raise ValueError(f"Input quantizer is not unsigned 8-bit with scale 1/255: {scale}, {zero_point}, {bits}, {attributes}")
    scaling = helper.make_node("Mul", [quant.input[0], quant.input[1]], [quant.output[0]], name="InputScale")
    model.graph.node.remove(quant)
    model.graph.node.insert(0, scaling)
    model.set_tensor_datatype(model.graph.input[0].name, DataType["UINT8"])
    return model


def detach_logit_scale(model):
    """Remove the final scalar multiplication, so the graph returns integer logits; return the scale.

    FINN would otherwise build a floating-point multiplier. One positive scale for all classes
    does not change the predicted class: real logits = scale * integer logits.
    """
    last = model.graph.node[-1]
    scale = model.get_initializer(last.input[1]) if last.op_type == "Mul" else None
    if scale is None or np.size(scale) != 1 or float(np.squeeze(scale)) <= 0:
        raise ValueError("Expected one positive scalar multiplication at the output")
    logits = last.input[0]
    producer = model.find_producer(logits)
    datatype = model.get_tensor_datatype(logits)
    if not datatype.is_integer():
        raise ValueError(f"Logits before the scale are {datatype.name}, not integers")
    output = model.graph.output[0].name
    model.graph.node.remove(last)
    producer.output[0] = output
    model.set_tensor_datatype(output, datatype)
    return float(np.squeeze(scale))


def read_words(path, bits):
    values = np.array([int(word, 16) for word in Path(path).read_text().split()], dtype=np.int64)
    return np.where(values >= 1 << (bits - 1), values - (1 << bits), values)


def load_golden(hw, index):
    """Pixels (NCHW), per-layer sums and codes (CHW) and logits of one exported test image."""
    hw = Path(hw)
    pixels = np.array([int(word, 16) for word in (hw / f"{index}_pixels.hex").read_text().split()])
    words = np.array([int(word, 16) for word in (hw / f"{index}_expected.hex").read_text().split()], dtype=np.int64)
    sums = words >> 4
    sums = np.where(sums >= 1 << 31, sums - (1 << 32), sums)
    trace = {}
    for name, (shape, offset) in TRACE.items():
        part = slice(offset, offset + int(np.prod(shape)))
        trace[name] = (sums[part].reshape(shape), (words[part] & 15).reshape(shape))
    return pixels.reshape(1, 3, 32, 32), trace


def reference_parameters(hw, channels_last_fc1):
    """Integer weights as (inputs, outputs) and thresholds as (channels, 15), in FINN's layout.

    Convolution weights are OIHW and FINN's windows are (kh, kw, channel). FC1 weights follow the
    CHW flatten. FINN streams the last feature map channel-last, so once the flatten is removed
    the rows of FC1 must be reordered from (c, h, w) to (h, w, c).
    """
    hw = Path(hw)
    weights = {}
    for name, shape in WEIGHT_SHAPES.items():
        w = read_words(hw / f"{name}_weights.mem", 4).reshape(shape)
        if name.startswith("conv"):
            w = w.transpose(0, 2, 3, 1)
        elif name == "fc1" and channels_last_fc1:
            w = w.reshape(64, 64, 4, 4).transpose(0, 2, 3, 1)
        weights[name] = w.reshape(shape[0], -1).T
    rows = read_words(hw / "thresholds.hex", 32).reshape(-1, 16)
    if rows[:, 15].any():
        raise ValueError("A BatchNorm slope is negative; the threshold comparison would have to be reversed")
    thresholds, start = {}, 0
    for name in LAYERS[:4]:
        stop = start + WEIGHT_SHAPES[name][0]
        thresholds[name] = rows[start:stop, :15]
        start = stop
    return weights, thresholds


def graph_parameters(model):
    """Weights and thresholds of the compute layers, in graph order."""
    nodes = model.graph.node
    weights = [model.get_initializer(n.input[1]) for n in nodes if n.op_type == "MatMul" or n.op_type.startswith("MVAU")]
    thresholds = [model.get_initializer(n.input[1]) for n in nodes if n.op_type.startswith(("MultiThreshold", "Thresholding"))]
    if len(weights) != 5 or len(thresholds) != 4:
        raise ValueError(f"Expected 5 weight and 4 threshold layers, found {len(weights)} and {len(thresholds)}")
    return dict(zip(LAYERS, weights)), dict(zip(LAYERS, thresholds))


def parameter_mismatches(model, hw, channels_last_fc1):
    """Number of weights and thresholds that differ from the integer reference, per layer.

    Sums are integers, so `sum >= t` equals `sum >= ceil(t)` and real thresholds are compared
    after rounding up. With no mismatch, the graph computes the same function as the integer model.
    """
    weights, thresholds = graph_parameters(model)
    ref_weights, ref_thresholds = reference_parameters(hw, channels_last_fc1)
    result = {}
    for name in LAYERS:
        if weights[name].shape != ref_weights[name].shape:
            raise ValueError(f"{name}: weights {weights[name].shape}, expected {ref_weights[name].shape}")
        result[f"{name}_weights"] = int((weights[name] != ref_weights[name]).sum())
    for name in LAYERS[:4]:
        if thresholds[name].shape != ref_thresholds[name].shape:
            raise ValueError(f"{name}: thresholds {thresholds[name].shape}, expected {ref_thresholds[name].shape}")
        result[f"{name}_thresholds"] = int((np.ceil(thresholds[name]) != ref_thresholds[name]).sum())
    return result


def trace_mismatches(model, context, trace):
    """Sums and codes that differ from a golden trace, for a streamlined graph run with full context."""
    result = {}
    layers = iter(LAYERS)
    for node in model.graph.node:
        if node.op_type == "MatMul":
            name, column = next(layers), 0
        elif node.op_type == "MultiThreshold":
            column = 1
        else:
            continue
        value = context[node.output[0]][0]
        if value.ndim == 3:
            value = value.transpose(2, 0, 1)
        result[f"{name}_{'codes' if column else 'sums'}"] = int((value != trace[name][column]).sum())
    return result


def write_report(path, content):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(content, indent=2) + "\n")
