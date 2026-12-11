from pathlib import Path

import torch
import yaml
from brevitas.core.scaling import ScalingImplType
from brevitas.nn import QuantIdentity, QuantLinear, QuantReLU
from brevitas.quant import Int8WeightPerTensorFloat, Uint8ActPerTensorFloatMaxInit

CONTRACT_PATH = Path(__file__).resolve().parents[1] / "configs" / "model.yaml"


def contract():
    return yaml.safe_load(CONTRACT_PATH.read_text(encoding="utf-8"))


def test_architecture_matches_course_specification():
    architecture = contract()["architecture"]
    assert architecture["input_shape"] == [3, 32, 32]
    assert architecture["conv_channels"] == [16, 32, 64]
    assert architecture["kernel_size"] == 3
    assert architecture["stride"] == architecture["padding"] == 1
    assert architecture["pool_kernel_size"] == architecture["pool_stride"] == 2
    height = architecture["input_shape"][1]
    for _ in architecture["conv_channels"]:
        height //= architecture["pool_stride"]
    assert architecture["conv_channels"][-1] * height**2 == 1024
    assert architecture["fc_features"] == [1024, 64, 10]
    assert architecture["block_order"] == ["conv", "batchnorm", "relu", "maxpool"]
    assert architecture["fc1_order"] == ["linear", "batchnorm", "relu"]


def test_input_and_accumulator_contract():
    config = contract()
    assert config["input"]["storage_dtype"] == "uint8"
    assert config["input"]["layout"] == "NCHW"
    assert config["input"]["divisor"] == 255
    assert config["input"]["channel_normalization"] is False
    assert config["architecture"]["flatten_order"] == "CHW"
    assert config["quantization"]["accumulator_bits"] == 32
    # Pre-BatchNorm bounds; folded bias/scale encodings remain unassigned.
    assert max(27 * 255 * 7, 1024 * 15 * 7) < 2**31
    assert config["output"]["training_dtype"] == "float32"
    assert config["output"]["deployment_integer_bits"] == 32
    assert config["export"]["owner"] is None


def test_training_conventions_are_explicit():
    config = contract()
    assert isinstance(config["seed"], int) and config["seed"] >= 0
    assert config["architecture"]["bias"] is False
    batchnorm = config["architecture"]["batchnorm"]
    assert batchnorm["eps"] > 0
    assert 0 < batchnorm["momentum"] <= 1
    assert batchnorm["affine"] is True
    assert batchnorm["track_running_stats"] is True


def test_unsigned_input_quantizer_preserves_all_pixel_codes():
    config = contract()["quantization"]
    quantizer = QuantIdentity(
        act_quant=Uint8ActPerTensorFloatMaxInit,
        bit_width=config["input_bits"],
        max_val=1.0,
        scaling_impl_type=ScalingImplType.CONST,
        return_quant_tensor=True,
    ).eval()
    pixels = torch.arange(256, dtype=torch.float32)
    result = quantizer(pixels / 255)
    assert result.bit_width.item() == 8
    assert not result.signed
    assert result.zero_point.item() == 0
    torch.testing.assert_close(result.scale, torch.tensor(1 / 255))
    torch.testing.assert_close(result.int().float(), pixels, rtol=0, atol=0)


def test_weight_codes_follow_symmetric_narrow_range():
    config = contract()["quantization"]
    assert config["weight_range"] == [-7, 7]
    assert config["weight_scale"] == "per_tensor_max_abs_div_7"
    layer = QuantLinear(
        5,
        1,
        bias=False,
        weight_quant=Int8WeightPerTensorFloat,
        weight_bit_width=config["weight_bits"],
    )
    with torch.no_grad():
        # Unit scale makes the half-integer ties exactly representable in FP32.
        layer.weight.copy_(torch.tensor([[-7.0, -3.5, 0.0, 3.5, 7.0]]))
    weights = layer.quant_weight()
    assert weights.bit_width.item() == 4
    assert weights.signed
    assert weights.zero_point.item() == 0
    torch.testing.assert_close(weights.scale, torch.tensor(1.0))
    torch.testing.assert_close(
        weights.int().float(),
        torch.tensor([[-7.0, -4.0, 0.0, 4.0, 7.0]]),
        rtol=0,
        atol=0,
    )


def test_activation_clipping_rounding_and_learned_scale():
    config = contract()["quantization"]
    assert config["activation_range"] == [0, 15]
    assert config["rounding"] == "nearest_ties_to_even"
    activation = QuantReLU(
        act_quant=Uint8ActPerTensorFloatMaxInit,
        bit_width=config["activation_bits"],
        max_val=config["activation_initial_max"],
        return_quant_tensor=True,
    )
    assert any(parameter.requires_grad for parameter in activation.parameters())
    result = activation(torch.tensor([-10.0, 0.0, 0.2, 0.6, 1.0, 6.0, 100.0]))
    assert result.bit_width.item() == 4
    assert not result.signed
    assert result.zero_point.item() == 0
    torch.testing.assert_close(result.scale, torch.tensor(6 / 15))
    torch.testing.assert_close(
        result.int().float(),
        torch.tensor([0.0, 0.0, 0.0, 2.0, 2.0, 15.0, 15.0]),
        rtol=0,
        atol=0,
    )
