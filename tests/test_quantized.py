import pytest
import torch
from brevitas.proxy.quant_proxy import QuantProxyFromInjector
from torch import nn

from model.quantized import QuantTinyCNV
from model.tinycnv import TinyCNV


def test_fp32_transfer_preserves_parameters_batchnorm_and_unquantized_function():
    torch.manual_seed(42)
    reference = TinyCNV().train()
    reference(torch.rand(2, 3, 32, 32))
    reference.eval()
    quantized = QuantTinyCNV.from_fp32(reference)
    assert not quantized.training
    for name, value in reference.state_dict().items():
        torch.testing.assert_close(quantized.state_dict()[name], value, rtol=0, atol=0)
    for module in quantized.modules():
        if isinstance(module, QuantProxyFromInjector):
            module.disable_quant = True
    inputs = torch.rand(2, 3, 32, 32)
    with torch.inference_mode():
        torch.testing.assert_close(quantized(inputs), reference(inputs), rtol=0, atol=0)


@pytest.mark.parametrize("batch_size", [1, 2])
def test_w4a4_ranges_and_fp32_logits(batch_size):
    model = QuantTinyCNV().eval()
    pixels = torch.arange(256.0).repeat(24).reshape(2, 3, 32, 32)[:batch_size]
    torch.testing.assert_close(model.input_quant(pixels / 255), pixels / 255)
    for name, module in model.named_modules():
        if isinstance(module, (nn.Conv2d, nn.Linear)):
            weights = module.quant_weight()
            assert weights.bit_width.item() == 4
            assert weights.signed and weights.zero_point.item() == 0
            assert weights.int().min() >= -7 and weights.int().max() <= 7
        if "relu" in name and hasattr(module, "act_quant"):
            values = module(torch.tensor([-10.0, 0.0, 0.2, 0.6, 1.0, 6.0, 100.0]))
            scale = module.act_quant.scale()
            torch.testing.assert_close(
                values / scale, torch.tensor([0.0, 0.0, 0.0, 2.0, 2.0, 15.0, 15.0])
            )
            assert module.act_quant.bit_width().item() == 4
            assert not module.act_quant.is_signed
    with torch.inference_mode():
        logits = model(pixels / 255)
    assert logits.shape == (batch_size, 10)
    assert logits.dtype == torch.float32 and torch.isfinite(logits).all()


def test_qat_gradients_and_checkpoint_round_trip(tmp_path):
    torch.manual_seed(42)
    model = QuantTinyCNV.from_fp32(TinyCNV()).train()
    inputs = torch.rand(2, 3, 32, 32)
    before = model.features.conv1.weight.detach().clone()
    optimizer = torch.optim.SGD(model.parameters(), lr=0.01)
    loss = nn.functional.cross_entropy(model(inputs), torch.tensor([1, 7]))
    loss.backward()
    assert all(
        parameter.grad is not None and torch.isfinite(parameter.grad).all()
        for parameter in model.parameters()
    )
    optimizer.step()
    assert not torch.equal(before, model.features.conv1.weight)
    model.eval()
    with torch.inference_mode():
        expected = model(inputs)
    path = tmp_path / "qat.pt"
    torch.save(model.state_dict(), path)
    restored = QuantTinyCNV().eval()
    restored.load_state_dict(torch.load(path, weights_only=True))
    with torch.inference_mode():
        torch.testing.assert_close(restored(inputs), expected, rtol=0, atol=0)
