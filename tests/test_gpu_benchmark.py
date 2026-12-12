import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import torch

from gpu import zeus
from gpu.benchmark import count_macs, summarize
from gpu.plot import plot_results
from gpu.power import summarize_samples
from model.evaluate import load_model
from model.quantized import QuantTinyCNV
from model.tinycnv import TinyCNV

# Output pixels x output channels x input channels x 3 x 3, then FC in x out.
EXPECTED_MACS = {
    "conv1": 32 * 32 * 16 * 3 * 9,
    "conv2": 16 * 16 * 32 * 16 * 9,
    "conv3": 8 * 8 * 64 * 32 * 9,
    "fc1": 1024 * 64,
    "fc2": 64 * 10,
}


@pytest.mark.parametrize("model_class", [TinyCNV, QuantTinyCNV])
def test_count_macs_matches_layer_shapes(model_class):
    assert count_macs(model_class().eval()) == EXPECTED_MACS


def test_summarize_reports_order_statistics():
    stats = summarize([4.0, 1.0, 3.0, 2.0])
    assert stats["mean"] == 2.5
    assert stats["median"] == 2.5
    assert stats["min"] == 1.0
    assert stats["max"] == 4.0
    assert stats["count"] == 4


@pytest.mark.parametrize("power_plot", ["power_trace.png", "mean_power.png"])
def test_plot_results_writes_figures_from_saved_results(tmp_path, power_plot):
    layers = {"conv1": 0.2, "bn1": 0.05, "fc2": 0.01, "unattributed": 0.04}
    run = {
        "model": "fp32",
        "batch_size": 1,
        "latency_ms_per_image": {"median": 0.3},
        "throughput_fps": {"mean": 3000.0},
        "power": {"trace": [[0.0, 20.0], [0.05, 21.0]]},
        "layer_time_ms_per_batch": layers,
    }
    if power_plot == "mean_power.png":
        run["power"] = {"mean_w": 20.5}
    results = {
        "environment": {"gpu": {"name": "Test GPU"}},
        "runs": [run, {**run, "batch_size": 64}],
    }
    paths = plot_results(results, tmp_path)
    assert {path.name for path in paths} == {
        "latency_throughput.png",
        power_plot,
        "layer_breakdown.png",
    }
    assert all(path.stat().st_size > 0 for path in paths)


def test_shared_inference_loads_saved_model(tmp_path):
    reference = TinyCNV().eval()
    path = tmp_path / "weights.pt"
    torch.save(
        {
            "model_class": "TinyCNV",
            "model_config": reference.config,
            "model": reference.state_dict(),
        },
        path,
    )
    restored, _ = load_model(path, "cpu")
    pixels = torch.rand(1, 3, 32, 32)
    assert not restored.training
    torch.testing.assert_close(restored(pixels), reference(pixels))


def test_smi_summary_uses_elapsed_time():
    rows = [(t, w, 20, 1000, 300, 50) for t, w in [(0, 10), (0.25, 20), (0.75, 30)]]
    result = summarize_samples(rows, 1, "nvidia_smi_trapezoid")
    assert result["energy_j"] == pytest.approx(23.75)
    assert result["mean_w"] == pytest.approx(23.75)


def test_zeus_uses_selected_device_energy(monkeypatch):
    monitor = Mock()
    monitor.end_window.return_value = SimpleNamespace(gpu_energy={1: 35}, time=2)
    factory = Mock(return_value=monitor)
    monkeypatch.setitem(
        sys.modules, "zeus.monitor", SimpleNamespace(ZeusMonitor=factory)
    )
    monkeypatch.setattr(zeus, "version", lambda name: "test")
    with zeus.measure(None, None, SimpleNamespace(index=1), 50) as power:
        monitor.begin_window.assert_called_once_with("benchmark")
    factory.assert_called_once_with(gpu_indices=[1], cpu_indices=[])
    assert power["energy_j"] == 35
    assert power["mean_w"] == 17.5
