"""Integer-only TinyCNV inference from the folded W4A4 checkpoint
Evaluates the full CIFAR-10 test set against the Brevitas model.

Runs uint8 RGB pixels through five integer MAC layers, threshold activations, max pooling and a CHW flatten.
FC2 returns signed integer logits
real logits equal `logit_scale * logits`.
"""

import argparse
import hashlib
import json
from collections import namedtuple
from pathlib import Path

import brevitas
import torch
from torch.nn import functional as F
from torch.utils.data import DataLoader

from model.data import build_cifar10_datasets
from model.folding import _accumulate, fold_batchnorm
from model.quantized import QuantTinyCNV

CHECKPOINT = Path("artifacts/seed42-v1/w4a4/best.pt")
NAMES = ["conv1", "conv2", "conv3", "fc1"]

# sums: accumulators, codes: 4-bit activations, outputs: input of next layer
Stage = namedtuple("Stage", "sums codes outputs")


def load_reference():
    checkpoint = torch.load(CHECKPOINT, map_location="cpu", weights_only=True)
    model = QuantTinyCNV(checkpoint["model_config"])
    model.load_state_dict(checkpoint["model"])
    return model.eval(), checkpoint


def stages(model):
    f = model.features
    return [
        (f.conv1, f.bn1, f.relu1),
        (f.conv2, f.bn2, f.relu2),
        (f.conv3, f.bn3, f.relu3),
        (model.fc1, model.bn4, model.relu4),
    ]


class IntegerTinyCNV:
    def __init__(self, model):
        self.folds = []
        scale = model.input_quant.act_quant.scale()
        for i, (layer, bn, relu) in enumerate(stages(model)):
            out_scale = relu.act_quant.scale()
            self.folds.append(fold_batchnorm(layer, bn, scale, out_scale, 255 if i == 0 else 15))
            scale = out_scale
        w = model.fc2.quant_weight()
        self.fc2_codes = w.int().long()
        self.logit_scale = (scale * w.scale).item()

    def forward(self, pixels):
        x = pixels.long()
        trace = {}
        for name, fold in zip(NAMES, self.folds):
            if name == "fc1":
                x = x.flatten(1)
            sums = _accumulate(x, fold.weight_codes)
            codes = fold.codes(sums).long()
            if name == "fc1":
                x = codes
            else:
                x = F.max_pool2d(codes.float(), 2).long()
            trace[name] = Stage(sums, codes, x)
        logits = x @ self.fc2_codes.T
        trace["fc2"] = Stage(logits, None, logits)
        return trace


def brevitas_forward(model, inputs, scales):
    # Activation codes of the Brevitas model, layer by layer.
    x = model.input_quant(inputs)
    codes = []
    for i, (layer, bn, relu) in enumerate(stages(model)):
        if i == 3:
            x = x.flatten(1)
        y = relu(bn(layer(x)))
        codes.append(torch.round(y.double() / scales[i]).long())
        x = F.max_pool2d(y, 2) if i < 3 else y
    return codes, model.fc2(x)


@torch.inference_mode()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("results/seed42-v1/integer-test.json"))
    args = parser.parse_args()
    torch.set_num_threads(4)

    model, checkpoint = load_reference()
    integer = IntegerTinyCNV(model)
    scales = [fold.output_scale for fold in integer.folds]
    seed = checkpoint["training_config"]["seed"]
    test = build_cifar10_datasets(args.data_root, config=checkpoint["data_config"], seed=seed)["test"]

    mismatches = {name: 0 for name in NAMES}
    elements = {name: 0 for name in NAMES}
    max_sum = {name: 0 for name in NAMES + ["fc2"]}
    int_correct = brevitas_correct = same = 0
    max_logit_diff = 0.0
    for inputs, labels in DataLoader(test, batch_size=500):
        trace = integer.forward(torch.round(inputs * 255).to(torch.uint8))
        codes, real_logits = brevitas_forward(model, inputs, scales)
        for name, ref in zip(NAMES, codes):
            mismatches[name] += (trace[name].codes != ref).sum().item()
            elements[name] += ref.numel()
        for name, value in max_sum.items():
            max_sum[name] = max(value, trace[name].sums.abs().max().item())

        logits = trace["fc2"].sums
        diff = (real_logits.double() / integer.logit_scale - logits).abs().max().item()
        max_logit_diff = max(max_logit_diff, diff)
        int_pred = logits.argmax(1)
        brevitas_pred = real_logits.argmax(1)
        int_correct += (int_pred == labels).sum().item()
        brevitas_correct += (brevitas_pred == labels).sum().item()
        same += (int_pred == brevitas_pred).sum().item()

    n = len(test)
    report = {
        "checkpoint_sha256": hashlib.sha256(CHECKPOINT.read_bytes()).hexdigest(),
        "split": "test",
        "samples": n,
        "integer_accuracy": int_correct / n,
        "brevitas_accuracy": brevitas_correct / n,
        "same_prediction": same,
        "different_prediction": n - same,
        # each model runs its own path, so one different code can spread to later layers
        "activation_code_mismatches": {name: [mismatches[name], elements[name]] for name in NAMES},
        "max_logit_difference": max_logit_diff,
        "logit_scale": integer.logit_scale,
        "max_abs_sum": max_sum,
        "sum_bounds": {name: fold.bounds.max().item() for name, fold in zip(NAMES, integer.folds)},
        "torch": torch.__version__,
        "brevitas": brevitas.__version__,
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
