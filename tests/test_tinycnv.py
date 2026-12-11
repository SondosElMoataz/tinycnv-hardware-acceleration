import pytest
import torch
from torch import nn

from model.tinycnv import TinyCNV, load_model_config


@pytest.mark.parametrize("batch_size", [1, 2])
def test_layer_shapes(batch_size):
    model = TinyCNV().eval()
    shapes = {}

    def capture(name):
        def hook(module, inputs, output):
            shapes[name] = tuple(output.shape)

        return hook

    handles = [
        module.register_forward_hook(capture(name))
        for name, module in model.named_modules()
        if isinstance(module, (nn.Conv2d, nn.MaxPool2d, nn.Linear))
    ]
    with torch.inference_mode():
        logits = model(torch.rand(batch_size, 3, 32, 32))
    for handle in handles:
        handle.remove()
    assert shapes == {
        "features.conv1": (batch_size, 16, 32, 32),
        "features.pool1": (batch_size, 16, 16, 16),
        "features.conv2": (batch_size, 32, 16, 16),
        "features.pool2": (batch_size, 32, 8, 8),
        "features.conv3": (batch_size, 64, 8, 8),
        "features.pool3": (batch_size, 64, 4, 4),
        "fc1": (batch_size, 64),
        "fc2": (batch_size, 10),
    }
    assert logits.dtype == torch.float32


def test_pooling_and_channel_major_flatten_order():
    model = TinyCNV()
    pooled = model.features.pool1(torch.arange(16.0).reshape(1, 1, 4, 4))
    torch.testing.assert_close(pooled, torch.tensor([[[[5.0, 7.0], [13.0, 15.0]]]]))
    features = torch.arange(2048.0).reshape(2, 64, 4, 4)
    flattened = model.flatten(features)
    assert flattened.shape == (2, 1024)
    assert flattened[0, 16] == features[0, 1, 0, 0]
    assert flattened[0, 1023] == features[0, 63, 3, 3]
    assert flattened[1, 0] == features[1, 0, 0, 0]


def test_backward_and_optimizer_step():
    torch.manual_seed(42)
    model = TinyCNV().train()
    optimizer = torch.optim.SGD(model.parameters(), lr=0.01)
    before = model.features.conv1.weight.detach().clone()
    logits = model(torch.rand(2, 3, 32, 32))
    loss = nn.functional.cross_entropy(logits, torch.tensor([2, 7]))
    loss.backward()
    assert torch.isfinite(loss)
    assert all(
        parameter.grad is not None and torch.isfinite(parameter.grad).all()
        for parameter in model.parameters()
    )
    optimizer.step()
    assert not torch.equal(before, model.features.conv1.weight)
    assert model.bn4.num_batches_tracked.item() == 1


def test_evaluation_preserves_batchnorm_and_returns_raw_logits():
    model = TinyCNV().eval()
    with torch.no_grad():
        model.fc2.weight.zero_()
    before = {name: buffer.clone() for name, buffer in model.named_buffers()}
    sample = torch.rand(1, 3, 32, 32)
    with torch.inference_mode():
        first = model(sample)
        second = model(sample)
    torch.testing.assert_close(first, torch.zeros(1, 10), rtol=0, atol=0)
    torch.testing.assert_close(first, second, rtol=0, atol=0)
    for name, buffer in model.named_buffers():
        torch.testing.assert_close(buffer, before[name], rtol=0, atol=0)


def test_bias_and_batchnorm_follow_configuration():
    config = load_model_config()
    config["architecture"]["batchnorm"]["eps"] = 0.002
    model = TinyCNV(config)
    for module in model.modules():
        if isinstance(module, (nn.Conv2d, nn.Linear)):
            assert module.bias is None
        if isinstance(module, (nn.BatchNorm2d, nn.BatchNorm1d)):
            assert module.eps == 0.002
            assert module.momentum == 0.1
            assert module.affine and module.track_running_stats
