import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import torch
from torch.nn import functional as F

from model.data import build_cifar10_datasets
from model.quantized import QuantTinyCNV


def compile_thresholds(gain, offset, bounds):
    """Compile round-to-even/clamp(gain * accumulator + offset, 0, 15).

    Coefficients are finite binary64 constants; Fraction preserves their exact
    rational values when deciding inclusive versus exclusive half-code ties.
    Thresholds are clipped only outside each proven accumulator domain.
    """
    if gain.ndim != 1 or gain.shape != offset.shape or gain.shape != bounds.shape:
        raise ValueError("Coefficients and bounds must be equal-length vectors.")
    if not torch.isfinite(gain).all() or not torch.isfinite(offset).all():
        raise ValueError("Folded coefficients must be finite.")
    if bounds.dtype != torch.int64 or (bounds < 0).any() or (bounds >= 2**31 - 1).any():
        raise ValueError("Accumulator bounds must fit signed 32-bit plus a sentinel.")
    thresholds, directions = [], []
    for slope, bias, bound in zip(
        gain.tolist(), offset.tolist(), bounds.tolist(), strict=True
    ):
        directions.append(-1 if slope < 0 else 1)
        row = []
        for code in range(1, 16):
            if slope == 0:
                threshold = -bound if round(Fraction(bias)) >= code else bound + 1
            else:
                boundary = (Fraction(2 * code - 1, 2) - Fraction(bias)) / abs(
                    Fraction(slope)
                )
                # At k-1/2, even k rounds up to k; odd k rounds down to k-1.
                threshold = (
                    math.ceil(boundary) if code % 2 == 0 else math.floor(boundary) + 1
                )
            row.append(min(bound + 1, max(-bound, threshold)))
        thresholds.append(row)
    return torch.tensor(thresholds, dtype=torch.int64), torch.tensor(
        directions, dtype=torch.int64
    )


@dataclass(frozen=True)
class FoldedBatchNorm:
    """Offline fold coefficients and integer-only hidden-activation thresholds."""

    weight_codes: torch.Tensor
    input_scale: torch.Tensor
    weight_scale: torch.Tensor
    output_scale: torch.Tensor
    gain: torch.Tensor
    offset: torch.Tensor
    bounds: torch.Tensor
    thresholds: torch.Tensor
    directions: torch.Tensor

    def codes(self, accumulator):
        """Return unsigned A4 codes for an in-range N,C or N,C,H,W integer sum."""
        if accumulator.dtype not in (torch.int32, torch.int64):
            raise TypeError("Accumulator must use an integer dtype (int32/int64).")
        if (
            accumulator.ndim not in (2, 4)
            or accumulator.shape[1] != self.bounds.numel()
        ):
            raise ValueError(
                "Accumulator must have the folded output-channel dimension."
            )
        shape = (1, -1, *([1] * (accumulator.ndim - 2)))
        bounds = self.bounds.reshape(shape)
        if (accumulator < -bounds).any() or (accumulator > bounds).any():
            raise ValueError(
                "Accumulator exceeds the proven bound; wrapping is forbidden."
            )
        oriented = accumulator.to(torch.int64) * self.directions.reshape(shape)
        thresholds = self.thresholds.reshape(*shape, 15)
        return (oriented.unsqueeze(-1) >= thresholds).sum(-1).to(torch.uint8)


@torch.no_grad()
def fold_batchnorm(layer, batchnorm, input_scale, output_scale, input_max):
    """Fold a bias-free W4 layer and frozen BatchNorm into A4 code space.

    Weight codes are never rescaled or re-quantized. Floating-point operations
    occur only in this offline compiler, not in FoldedBatchNorm.codes.
    """
    if layer.training or batchnorm.training:
        raise ValueError("Layer and BatchNorm must be in eval mode.")
    if (
        not batchnorm.affine
        or batchnorm.running_mean is None
        or batchnorm.running_var is None
    ):
        raise ValueError(
            "BatchNorm requires affine parameters and frozen running statistics."
        )
    if layer.bias is not None or input_max not in (15, 255):
        raise ValueError(
            "Expected the bias-free W4A4 model with unsigned A4/A8 inputs."
        )
    scales = [input_scale, output_scale]
    weight = layer.quant_weight()
    scales.append(weight.scale)
    if any(
        scale.numel() != 1 or not torch.isfinite(scale).all() or (scale <= 0).any()
        for scale in scales
    ):
        raise ValueError("Each scale must be a finite positive per-tensor scalar.")
    if (
        weight.bit_width.item() != 4
        or not weight.signed
        or weight.zero_point.item() != 0
    ):
        raise ValueError("Expected symmetric signed W4 weights with zero point zero.")
    codes = weight.int().detach().to(device="cpu", dtype=torch.int64).clone()
    if (codes < -7).any() or (codes > 7).any():
        raise ValueError("Weight codes must be in the contracted narrow range [-7, 7].")
    input_scale, output_scale, weight_scale = [
        scale.detach().cpu().double().reshape(()) for scale in scales
    ]
    alpha = batchnorm.weight.detach().cpu().double() / torch.sqrt(
        batchnorm.running_var.detach().cpu().double() + batchnorm.eps
    )
    beta = (
        batchnorm.bias.detach().cpu().double()
        - batchnorm.running_mean.detach().cpu().double() * alpha
    )
    gain = input_scale * weight_scale * alpha / output_scale
    offset = beta / output_scale
    bounds = input_max * codes.abs().flatten(1).sum(1)
    thresholds, directions = compile_thresholds(gain, offset, bounds)
    return FoldedBatchNorm(
        codes,
        input_scale,
        weight_scale,
        output_scale,
        gain,
        offset,
        bounds,
        thresholds,
        directions,
    )


def _accumulate(inputs, weights):
    if weights.ndim == 2:
        return inputs @ weights.T
    # TinyCNV's fixed 3x3, stride-one, pad-one convolution, using integer MACs.
    patches = F.pad(inputs, (1, 1, 1, 1)).unfold(2, 3, 1).unfold(3, 3, 1)
    patches = patches.permute(0, 2, 3, 1, 4, 5)
    sums = patches.reshape(*patches.shape[:3], -1) @ weights.flatten(1).T
    return sums.permute(0, 3, 1, 2).contiguous()


@torch.inference_mode()
def audit_folding(reference, pixels):
    """Compare each fold on Brevitas stage inputs; not an integer network replay."""
    if reference.training or pixels.dtype != torch.uint8:
        raise ValueError("Audit requires an eval reference and uint8 RGB pixels.")
    values = reference.input_quant(pixels.float() / 255)
    input_scale = reference.input_quant.act_quant.scale()
    stages = [
        (
            f"conv{i}",
            getattr(reference.features, f"conv{i}"),
            getattr(reference.features, f"bn{i}"),
            getattr(reference.features, f"relu{i}"),
        )
        for i in range(1, 4)
    ] + [("fc1", reference.fc1, reference.bn4, reference.relu4)]
    report = {}
    for index, (name, layer, bn, activation) in enumerate(stages):
        if name == "fc1":
            values = reference.flatten(values)
        output_scale = activation.act_quant.scale()
        folded = fold_batchnorm(
            layer, bn, input_scale, output_scale, 255 if index == 0 else 15
        )
        input_codes = torch.round(values.double() / folded.input_scale).long()
        if (input_codes < 0).any() or (input_codes > (255 if index == 0 else 15)).any():
            raise ValueError("Stage input codes exceed the unsigned activation range.")
        torch.testing.assert_close(
            input_codes.double() * folded.input_scale,
            values.double(),
            rtol=1e-6,
            atol=1e-7,
        )
        accumulator = _accumulate(input_codes, folded.weight_codes)
        affine_shape = (1, -1, *([1] * (accumulator.ndim - 2)))
        folded_values = (
            accumulator.double() * folded.gain.reshape(affine_shape)
            + folded.offset.reshape(affine_shape)
        ) * folded.output_scale
        actual_bn = bn(layer(values))
        # Reassociation and binary64 offline folding do not preserve FP32 kernels bitwise.
        torch.testing.assert_close(
            folded_values, actual_bn.double(), rtol=5e-5, atol=2e-5
        )
        actual_activation = activation(actual_bn)
        expected_codes = torch.round(
            actual_activation.double() / folded.output_scale
        ).long()
        actual_codes = folded.codes(accumulator).long()
        report[name] = {
            "elements": actual_codes.numel(),
            "activation_code_mismatches": (actual_codes != expected_codes).sum().item(),
            "max_activation_code_error": (actual_codes - expected_codes)
            .abs()
            .max()
            .item(),
            "max_bn_absolute_error": (folded_values - actual_bn).abs().max().item(),
            "accumulator_bound_max": folded.bounds.max().item(),
            "negative_slopes": (folded.directions < 0).sum().item(),
            "zero_slopes": (folded.gain == 0).sum().item(),
        }
        # Feed the original Brevitas output to the next stage to isolate each fold.
        values = F.max_pool2d(actual_activation, 2) if index < 3 else actual_activation
        input_scale = output_scale
    return report


def main():
    parser = argparse.ArgumentParser(
        description="Audit frozen W4A4 BatchNorm folding on CPU."
    )
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.samples < 1:
        parser.error("Use a new output file and a positive sample count.")
    torch.set_num_threads(2)
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    if checkpoint["model_class"] != "QuantTinyCNV":
        raise ValueError("Folding requires the W4A4 reference checkpoint.")
    model = QuantTinyCNV(checkpoint["model_config"])
    model.load_state_dict(checkpoint["model"], strict=True)
    model.eval()
    dataset = build_cifar10_datasets(
        args.data_root,
        config=checkpoint["data_config"],
        seed=checkpoint["training_config"]["seed"],
    )["validation"]
    if args.samples > len(dataset):
        parser.error("Sample count exceeds the validation split.")
    pixels = torch.stack(
        [torch.round(dataset[i][0] * 255).to(torch.uint8) for i in range(args.samples)]
    )
    report = {
        "checkpoint_sha256": hashlib.sha256(args.checkpoint.read_bytes()).hexdigest(),
        "samples": args.samples,
        "validation_indices": dataset.indices[: args.samples],
        "device": "cpu",
        "torch_version": torch.__version__,
        "affine_tolerance": {"rtol": 5e-5, "atol": 2e-5},
        "scope": "Independent BN stages on Brevitas inputs, not integer-only network inference",
        "stages": audit_folding(model, pixels),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
