from fractions import Fraction
from pathlib import Path

import pytest
import torch
from brevitas.nn import QuantLinear
from torch import nn

from model.folding import audit_folding, compile_thresholds, fold_batchnorm
from model.quantized import QuantTinyCNV


def test_integer_thresholds_match_independent_rational_rounding():
    # Includes exact half ties, negative/zero slopes and thresholds outside range.
    gain = torch.tensor([0.5, -0.5, 0.0, 0.0, 1e-30], dtype=torch.float64)
    offset = torch.tensor([0.0, 8.0, 2.5, 3.5, 100.0], dtype=torch.float64)
    bounds = torch.full((5,), 40, dtype=torch.int64)
    thresholds, direction = compile_thresholds(gain, offset, bounds)
    accumulators = torch.arange(-40, 41, dtype=torch.int64)[:, None]
    actual = ((accumulators * direction)[..., None] >= thresholds).sum(-1)
    expected = torch.tensor(
        [
            [
                min(15, max(0, round(Fraction(float(g)) * int(a) + Fraction(float(b)))))
                for g, b in zip(gain, offset, strict=True)
            ]
            for a in range(-40, 41)
        ]
    )
    torch.testing.assert_close(actual, expected, rtol=0, atol=0)
    assert thresholds.abs().max() <= 41


def test_folding_preserves_weight_codes_and_handles_bn_sign_and_bias():
    layer = QuantLinear(2, 3, bias=False, weight_bit_width=4).eval()
    bn = nn.BatchNorm1d(3).eval()
    with torch.no_grad():
        layer.weight.copy_(torch.tensor([[7.0, -7.0], [3.0, 2.0], [-1.0, 4.0]]))
        bn.weight.copy_(torch.tensor([1.0, -2.0, 0.0]))
        bn.bias.copy_(torch.tensor([0.25, 2.0, 0.75]))
        bn.running_mean.copy_(torch.tensor([1.0, -1.0, 2.0]))
        bn.running_var.copy_(torch.tensor([1.0, 4.0, 2.0]))
    before = {key: value.clone() for key, value in layer.state_dict().items()}
    folded = fold_batchnorm(layer, bn, torch.tensor(0.25), torch.tensor(0.125), 15)
    torch.testing.assert_close(folded.weight_codes, layer.quant_weight().int().long())
    for key, value in before.items():
        torch.testing.assert_close(layer.state_dict()[key], value, rtol=0, atol=0)
    inputs = torch.tensor([[0, 3], [15, 2]], dtype=torch.int64)
    accumulator = inputs @ folded.weight_codes.T
    expected = bn(layer(inputs.float() * 0.25))
    actual = (accumulator.double() * folded.gain + folded.offset) * folded.output_scale
    torch.testing.assert_close(actual, expected.double(), rtol=2e-6, atol=2e-6)
    codes = folded.codes(accumulator)
    assert codes.dtype == torch.uint8
    assert torch.equal(codes[:, 2], torch.tensor([6, 6], dtype=torch.uint8))
    with pytest.raises(ValueError, match="bound"):
        folded.codes(torch.full((1, 3), 2**31, dtype=torch.int64))
    with pytest.raises(TypeError, match="integer"):
        folded.codes(accumulator.float())


def test_folding_rejects_training_bn_and_invalid_scales():
    layer = QuantLinear(2, 3, bias=False, weight_bit_width=4).eval()
    bn = nn.BatchNorm1d(3)
    with pytest.raises(ValueError, match="eval"):
        fold_batchnorm(layer, bn, torch.tensor(0.25), torch.tensor(0.125), 15)
    bn.eval()
    for scale in (0.0, -1.0, float("nan")):
        with pytest.raises(ValueError, match="scale"):
            fold_batchnorm(layer, bn, torch.tensor(scale), torch.tensor(0.125), 15)


def test_retained_checkpoint_stage_audit_does_not_mutate_reference():
    path = Path(__file__).resolve().parents[1] / "artifacts/seed42-v1/w4a4/best.pt"
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    model = QuantTinyCNV(checkpoint["model_config"])
    model.load_state_dict(checkpoint["model"], strict=True)
    model.eval()
    before = {key: value.clone() for key, value in model.state_dict().items()}
    pixels = (
        torch.arange(256, dtype=torch.int64)
        .to(torch.uint8)
        .repeat(24)
        .reshape(2, 3, 32, 32)
    )
    report = audit_folding(model, pixels)
    assert set(report) == {"conv1", "conv2", "conv3", "fc1"}
    assert all(row["accumulator_bound_max"] < 2**31 for row in report.values())
    assert all(row["max_activation_code_error"] <= 1 for row in report.values())
    for key, value in before.items():
        torch.testing.assert_close(model.state_dict()[key], value, rtol=0, atol=0)
