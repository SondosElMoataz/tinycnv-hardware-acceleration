"""Pack golden images for the AXI-stream testbench of a FINN design. Runs in the FINN container.

    python finn/flow/stream_vectors.py --build build/finn/<name>/hardware --output build/finn/<name>/sim

Element 0 of a transfer is in the least significant bits, as in FINN's own simulation driver.
"""

import argparse
import json
from pathlib import Path

import numpy as np
import tinycnv_graph as graph
from qonnx.core.modelwrapper import ModelWrapper
from qonnx.custom_op.registry import getCustomOp

from build import HW


def pack(values, bits):
    """Integer transfers from an array (transfers, elements)."""
    mask = (1 << bits) - 1
    return [sum((int(v) & mask) << (bits * i) for i, v in enumerate(row)) for row in values]


def write_hex(path, words, width):
    digits = (width + 3) // 4
    path.write_text("".join(f"{word:0{digits}x}\n" for word in words))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--images", type=int, default=8)
    args = parser.parse_args()

    model = ModelWrapper(str(args.build / "intermediate_models/step_create_stitched_ip.onnx"))
    first = getCustomOp(model.find_consumer(model.graph.input[0].name))
    last = getCustomOp(model.find_producer(model.graph.output[0].name))
    in_elements, out_elements = first.get_folded_input_shape()[-1], last.get_folded_output_shape()[-1]
    in_bits = model.get_tensor_datatype(model.graph.input[0].name).bitwidth()
    out_bits = model.get_tensor_datatype(model.graph.output[0].name).bitwidth()
    in_width, out_width = first.get_instream_width_padded(), last.get_outstream_width_padded()

    pixels, logits = [], []
    for index in range(args.images):
        image, trace = graph.load_golden(HW, index)
        pixels.append(image[0].transpose(1, 2, 0).reshape(-1, in_elements))
        logits.append(trace["fc2"][0].reshape(-1, out_elements))
    args.output.mkdir(parents=True, exist_ok=True)
    write_hex(args.output / "in.hex", pack(np.concatenate(pixels), in_bits), in_width)
    write_hex(args.output / "out.hex", pack(np.concatenate(logits), out_bits), out_width)
    defines = {
        "IN_WIDTH": in_width,
        "OUT_WIDTH": out_width,
        "OUT_VALID_BITS": out_bits * out_elements,
        "IN_WORDS": len(pixels[0]),
        "OUT_WORDS": len(logits[0]),
        "IMAGES": args.images,
        "CLOCK_NS": json.loads((args.build / "build.json").read_text())["pins"]["CLOCK_NS"],
    }
    (args.output / "stream.vh").write_text("".join(f"`define {k} {v}\n" for k, v in defines.items()))
    print(defines)


if __name__ == "__main__":
    main()
