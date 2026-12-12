"""Export the W4A4 checkpoint to QONNX for FINN and compare it with Brevitas.

The graph input is float RGB pixels / 255 (N,3,32,32), the output is FP32 logits.
Both the raw export and the cleaned graph are run on CIFAR-10 test images.
"""

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path

import numpy as np
import torch
from brevitas.export import export_qonnx
from qonnx.core.modelwrapper import ModelWrapper
from qonnx.core.onnx_exec import execute_onnx
from qonnx.transformation.infer_shapes import InferShapes
from qonnx.util.cleanup import cleanup

from model.data import build_cifar10_datasets
from model.integer_reference import CHECKPOINT, load_reference


def run_onnx(path, images):
    model = ModelWrapper(str(path)).transform(InferShapes())
    name_in = model.graph.input[0].name
    name_out = model.graph.output[0].name
    outputs = [execute_onnx(model, {name_in: x[None].numpy()})[name_out] for x in images]
    return np.concatenate(outputs)


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/seed42-v1/qonnx"))
    parser.add_argument("--images", type=int, default=100)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    raw = args.output / "tinycnv_w4a4_raw.onnx"
    clean = args.output / "tinycnv_w4a4.onnx"

    model, checkpoint = load_reference()
    export_qonnx(model, input_t=torch.zeros(1, 3, 32, 32), export_path=str(raw))
    cleanup(str(raw), out_file=str(clean))

    seed = checkpoint["training_config"]["seed"]
    test = build_cifar10_datasets(args.data_root, config=checkpoint["data_config"], seed=seed)["test"]
    images = [test[i][0] for i in range(args.images)]
    labels = np.array([test[i][1] for i in range(args.images)])
    brevitas_logits = model(torch.stack(images)).numpy()

    report = {
        "checkpoint_sha256": hashlib.sha256(CHECKPOINT.read_bytes()).hexdigest(),
        "test_images": args.images,
        "brevitas_accuracy": float((brevitas_logits.argmax(1) == labels).mean()),
    }
    for name, path in (("raw", raw), ("clean", clean)):
        logits = run_onnx(path, images)
        report[name] = {
            "file": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "accuracy": float((logits.argmax(1) == labels).mean()),
            "same_prediction_as_brevitas": int((logits.argmax(1) == brevitas_logits.argmax(1)).sum()),
            "max_logit_difference": float(np.abs(logits - brevitas_logits).max()),
        }
    report["versions"] = {
        p: importlib.metadata.version(p) for p in ("torch", "brevitas", "qonnx", "onnx", "onnxruntime")
    }
    out = Path("results/seed42-v1/qonnx-export.json")
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
