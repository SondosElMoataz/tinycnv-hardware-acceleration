"""FINN workflow parts that need neither FINN nor Xilinx tools."""

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from onnx import TensorProto, helper
from qonnx.core.modelwrapper import ModelWrapper
from qonnx.core.onnx_exec import execute_onnx
from qonnx.util.basic import qonnx_make_model

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "finn/flow"))

import report
import tinycnv_graph as graph

HW = ROOT / "artifacts/seed42-v1/hw"


def input_quantizer(scale=1 / 255, bits=8.0):
    """Quantizer followed by a scaled output, the two float boundaries of the exported graph."""
    nodes = [
        helper.make_node("Quant", ["x", "scale", "zero", "bits"], ["q"], domain="qonnx.custom_op.general", signed=0, narrow=0, rounding_mode="ROUND"),
        helper.make_node("Mul", ["q", "logit_scale"], ["y"]),
    ]
    shape = [1, 256]
    proto = helper.make_graph(nodes, "g", [helper.make_tensor_value_info("x", TensorProto.FLOAT, shape)], [helper.make_tensor_value_info("y", TensorProto.FLOAT, shape)])
    model = ModelWrapper(qonnx_make_model(proto))
    for name, value in {"scale": scale, "zero": 0.0, "bits": bits, "logit_scale": 0.5}.items():
        model.set_initializer(name, np.array(value, dtype=np.float32))
    model.set_tensor_shape("q", shape)
    return model


def test_integer_input_matches_the_quantizer_for_every_pixel_code():
    codes = np.arange(256, dtype=np.float32)[None]
    expected = execute_onnx(input_quantizer(), {"x": codes / np.float32(255)})["y"]
    model = graph.use_integer_input(input_quantizer())
    assert model.get_tensor_datatype("x").name == "UINT8"
    np.testing.assert_array_equal(execute_onnx(model, {"x": codes})["y"], expected)


@pytest.mark.parametrize("changed", [{"scale": 1 / 128}, {"bits": 7.0}])
def test_integer_input_rejects_other_quantizers(changed):
    with pytest.raises(ValueError, match="1/255"):
        graph.use_integer_input(input_quantizer(**changed))


def test_logit_scale_is_not_detached_from_real_values():
    with pytest.raises(ValueError, match="not integers"):
        graph.detach_logit_scale(input_quantizer())


def test_reference_parameters_reproduce_the_golden_fc1_sums():
    """FC1 on the channel-last stream must give the sums recorded for the CHW flatten."""
    weights, thresholds = graph.reference_parameters(HW, channels_last_fc1=True)
    _, trace = graph.load_golden(HW, 0)
    codes = trace["conv3"][1]
    pooled = codes.reshape(64, 4, 2, 4, 2).max(axis=(2, 4))
    sums = pooled.transpose(1, 2, 0).reshape(-1) @ weights["fc1"]
    np.testing.assert_array_equal(sums, trace["fc1"][0])
    np.testing.assert_array_equal((sums[:, None] >= thresholds["fc1"]).sum(axis=1), trace["fc1"][1])


def fake_build(tmp_path, wns=0.5, failed=False, interval=73728, vivado="2026.2"):
    hardware, impl = tmp_path / "hardware", tmp_path / "impl"
    for directory in (hardware / "report", hardware / "verification_output", impl):
        directory.mkdir(parents=True)
    (hardware / "build.json").write_text(json.dumps({"config": "x", "pins": {"CLOCK_NS": "10.0", "XILINX_VERSION": "2026.2"}, "fingerprint": "f"}))
    (hardware / "report/estimate_network_performance.json").write_text(json.dumps({"max_cycles": interval, "critical_path_cycles": 400000}))
    (hardware / "report/estimate_layer_resources.json").write_text(json.dumps({"total": {"LUT": 1}}))
    performance = {"latency_cycles": 200000, "interval_cycles": interval, "interval_is_steady_state": True}
    (hardware / "report/rtlsim_performance.json").write_text(json.dumps(performance))
    (hardware / f"verification_output/verify_stitched_ip_rtlsim_0_{'FAIL' if failed else 'SUCCESS'}.npy").touch()
    (impl / "timing.txt").write_text(f"vivado_version {vivado}\nperiod_ns 10.0\nwns_ns {wns}\nwhs_ns 0.01\n")
    for name in ("utilization.rpt", "power.rpt"):  # real Vivado reports of this device
        (impl / name).write_text((ROOT / "results/rtl/gating0" / name).read_text())
    return tmp_path


def test_report_separates_evidence_and_uses_the_interval_for_throughput(tmp_path):
    results = report.collect(fake_build(tmp_path))
    kinds = ("analytical_estimate", "simulation", "post_implementation", "derived")
    assert [results[kind]["evidence"] for kind in kinds] == list(kinds)
    assert results["post_implementation"]["utilization"]["luts"]["used"] == 10679
    derived = results["derived"]
    assert derived["latency_ms"] == pytest.approx(2.0)
    assert derived["throughput_fps"] == pytest.approx(1e8 / 73728)
    assert derived["energy_mj_power_x_latency"] == pytest.approx(0.723 * 2.0)


@pytest.mark.parametrize(("change", "message"), [({"wns": -0.1}, "Timing is not met"), ({"failed": True}, "did not verify"), ({"vivado": "2024.2"}, "but built for 2026.2")])
def test_report_refuses_invalid_results(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        report.collect(fake_build(tmp_path, **change))


def test_saif_window_covers_whole_images_after_the_pipeline_is_full():
    window = report.saif_window({"latency_cycles": 1000, "interval_cycles": 300}, period_ns=10.0)
    assert window["WINDOW_NS"] == 2 * 300 * 10
    assert window["WARMUP_NS"] >= (1000 + 300) * 10
    assert window["PERIOD_PS"] == 10000
    # Inputs must still be arriving when recording stops.
    assert window["FRAMES"] * 300 * 10 >= window["WARMUP_NS"] + window["WINDOW_NS"]


def test_result_directory_separates_evidence_and_has_valid_checksums(tmp_path):
    build, output = fake_build(tmp_path / "build"), tmp_path / "results"
    results = {**report.collect(build), "config": "base"}
    report.write_results(build, output, results)
    listed = dict(reversed(line.split("  ")) for line in (output / "SHA256SUMS").read_text().splitlines())
    expected = {"results.json", "inputs/folding.json", "simulation/rtlsim_performance.json", "post_implementation/power.rpt"}
    assert expected <= set(listed)
    for name, digest in listed.items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == digest


def test_comparison_takes_latency_and_throughput_from_different_cycles(tmp_path):
    sys.path.insert(0, str(ROOT))
    from analysis import benchmark_table as table

    results = {**report.collect(fake_build(tmp_path)), "config": "x", "functional": {"accuracy": 0.8162}}
    column = table.finn(results)
    assert column["batch1"]["latency_ms"] == pytest.approx(2.0)
    assert column["steady"]["fps"] == pytest.approx(1e8 / 73728)
    assert column["batch1"]["energy_mj"] == pytest.approx(results["derived"]["energy_mj_power_x_latency"])
    # An estimate must not appear as a column.
    (tmp_path / "out/x").mkdir(parents=True)
    (tmp_path / "out/x/results.json").write_text(json.dumps({"config": "x", "analytical_estimate": {}}))
    assert table.finn_columns(tmp_path / "out") == {}


def test_rtl_v2_partners_match_the_measured_design():
    selected = json.loads((ROOT / "results/finn/estimates/selected.json").read_text())
    reference, chosen = selected["rtl_v2_reference"], selected["selected"]
    v2 = json.loads((ROOT / "results/rtl_v2/4ns/results.json").read_text())
    assert reference["interval_cycles"] == v2["simulation"]["interval_cycles"]
    assert reference["dsp"] == v2["utilization"]["DSPs"]["used"]
    assert all(chosen["v2_resources"][key] <= reference[key] for key in ("lut", "bram36", "dsp"))
    assert chosen["v2_throughput_narrow"]["widest_stream_bytes"] <= 512 < chosen["v2_throughput"]["widest_stream_bytes"]
    for name in ("v2_throughput", "v2_throughput_narrow", "v2_resources"):
        assert float((ROOT / "finn/configs" / name / "clock_ns").read_text()) == 1000 / v2["clock_mhz"]
