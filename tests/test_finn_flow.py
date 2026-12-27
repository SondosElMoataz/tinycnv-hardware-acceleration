"""FINN workflow parts that need neither FINN nor Xilinx tools."""

import hashlib
import json
import os
import subprocess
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


def test_results_use_the_signoff_period_when_the_target_was_missed(tmp_path):
    build = fake_build(tmp_path)
    (build / "impl/timing.txt").write_text("vivado_version 2026.2\ntarget_period_ns 10.0\nperiod_ns 12.5\nwns_ns 0.004\nwhs_ns 0.01\n")
    results = report.collect(build)
    assert results["derived"]["throughput_fps"] == pytest.approx(8e7 / 73728)
    assert results["post_implementation"]["timing"]["target_period_ns"] == 10.0
    assert report.saif_window({"latency_cycles": 1000, "interval_cycles": 300}, results["post_implementation"]["timing"]["period_ns"])["PERIOD_PS"] == 12500


def test_saif_window_covers_whole_images_after_verified_ones():
    window = report.saif_window({"latency_cycles": 1000, "interval_cycles": 300}, period_ns=10.0)
    assert window["PERIOD_PS"] == 10000
    assert window["DUMP_AFTER"] == 4
    assert window["DUMP_CYCLES"] == 2 * 300
    # Inputs must still be arriving when recording stops: the fourth image leaves after latency + 3 intervals.
    assert (window["FRAMES"] - 1) * 300 >= 1000 + 3 * 300 + window["DUMP_CYCLES"]


@pytest.mark.parametrize(
    ("line", "code", "expected_attempts"),
    [
        ("FUNCTIONAL FAILURE: the netlist outputs differ from the golden logits", 3, 1),
        ("AssertionError: Simulation differs from the integer logits: ['verify_x_0_FAIL.npy']", 3, 1),
        ("#     functional_failure \"echoed source, not a result\"", 1, 3),
        ("Killed", 1, 3),
    ],
)
def test_launcher_retries_interruptions_but_not_wrong_results(tmp_path, line, code, expected_attempts):
    """The real run.sh and build.sh, with one stage replaced by a failing command."""
    finn = tmp_path / "finn"
    (finn / "configs/x").mkdir(parents=True)
    (finn / "configs/x/folding.json").write_text("{}")
    (finn / "versions.env").write_text((ROOT / "finn/versions.env").read_text())
    (tmp_path / "message").write_text(line + "\n")
    driver = (ROOT / "finn/run.sh").read_text()
    stage = "run_stage() {\n"
    assert driver.count(stage) == 1
    (finn / "run.sh").write_text(driver.replace(stage, stage + f"  cat {tmp_path}/message; return 1\n"))
    (finn / "build.sh").write_text((ROOT / "finn/build.sh").read_text().replace("sleep 60", "sleep 0"))
    for script in ("run.sh", "build.sh"):
        (finn / script).chmod(0o755)
    (tmp_path / "builds/x/logs").mkdir(parents=True)  # "start" creates it
    environment = {**os.environ, "FINN_BUILD_ROOT": str(tmp_path / "builds"), "XILINXD_LICENSE_FILE": "none"}
    done = subprocess.run([finn / "build.sh", "run", "x"], check=False, env=environment, capture_output=True, text=True, timeout=60)
    assert done.returncode == code, done.stdout + done.stderr
    assert (tmp_path / "builds/x/logs/build.log").read_text().count("== attempt") == expected_attempts


@pytest.mark.parametrize(
    ("words", "weights", "refused"),
    [
        (1, None, True),  # placed before the check existed
        (1, "MVAU_rtl_0 words=1 width=8 memory=registers ones=3 restored=3\n", True),  # interrupted before the final check
        (1, "MVAU_rtl_0 after_optimization ones_checked=3 grounded=0\n", False),
        (3, None, False),
    ],
)
def test_faulty_implementation_is_not_resumed_or_reported(tmp_path, words, weights, refused):
    finn, build = tmp_path / "finn", tmp_path / "builds/x"
    (finn / "configs/x").mkdir(parents=True)
    (finn / "configs/x/folding.json").write_text("{}")
    for name in ("run.sh", "versions.env"):
        (finn / name).write_text((ROOT / "finn" / name).read_text())
    wrapper = build / "hardware/stitched_ip/ip/verilog/rtl_ops/MVAU_rtl_0/MVAU_rtl_0_memstream_wrapper.v"
    wrapper.parent.mkdir(parents=True)
    wrapper.write_text(f"\tparameter  SETS = 1,\n\tparameter  DEPTH = {words},\n")
    (build / "impl").mkdir()
    (build / "impl/post_route.dcp").touch()
    (build / "impl/timing.txt").write_text("period_ns 3.0\nwns_ns 0.4\nwhs_ns 0.007\n")
    if weights:
        (build / "impl/weights.txt").write_text(weights)
    (finn / "flow").mkdir()
    (finn / "flow/report.py").write_text("print('REPORTED')\n")
    environment = {**os.environ, "FINN_BUILD_ROOT": str(tmp_path / "builds"), "XILINXD_LICENSE_FILE": "none"}
    done = subprocess.run(["bash", finn / "run.sh", "report", "x"], check=False, env=environment, capture_output=True, text=True, timeout=60)
    assert done.returncode == (3 if refused else 0), done.stdout + done.stderr
    assert ("REPORTED" in done.stdout) != refused


def test_vcd_activity_becomes_saif(tmp_path):
    vcd = """$timescale 1ps $end
$scope module tb $end $scope module dut $end
$var wire 1 ! clk $end
$var wire 2 " bus [1:0] $end
$var wire 2 " \\part.of [1:0] $end
$upscope $end $upscope $end
$enddefinitions $end
#100
$dumpvars
0!
b01 "
$end
#110
1!
b11 "
#130
0!
$dumpoff
x!
"""
    source, target, netlist = tmp_path / "a.vcd", tmp_path / "a.saif", tmp_path / "a.v"
    netlist.write_text("module chip\n   (clk);\n  input clk;\n  wire [1:0]bus;\n  wire [7:6]\\part.of ;\nendmodule\n")
    source.write_text(vcd.replace("$end $scope", "$end\n$scope").replace("$end $upscope", "$end\n$upscope"))
    subprocess.run([sys.executable, ROOT / "finn/flow/vcd2saif.py", source, target, netlist, "chip"], check=True)
    text = target.read_text()
    assert "(DURATION 30)" in text
    assert "(clk (T0 10) (T1 20) (TX 0) (TZ 0) (TB 0) (TC 2))" in text
    assert "(bus\\[0\\] (T0 0) (T1 30) (TX 0) (TZ 0) (TB 0) (TC 0))" in text
    # XSim renumbers the slice [7:6] to [1:0].
    assert "(\\\\part\\.of\\ \\[7\\] (T0 10) (T1 20)" in text
    assert "(\\\\part\\.of\\ \\[1\\]" not in text
    assert "(bus\\[1\\] (T0 10) (T1 20) (TX 0) (TZ 0) (TB 0) (TC 1))" in text


def test_result_directory_separates_evidence_and_has_valid_checksums(tmp_path):
    build, output = fake_build(tmp_path / "build"), tmp_path / "results"
    results = {**report.collect(build), "config": "base"}
    report.write_results(build, output, results)
    published = "".join(path.read_text() for path in output.rglob("*") if path.is_file())
    assert "| Host" not in published
    assert str(ROOT) not in published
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


def test_v2_candidates_keep_their_promises():
    found = json.loads((ROOT / "results/finn/estimates/v2_candidates.json").read_text())
    reference, designs = found["reference"], found["designs"]
    v2 = json.loads((ROOT / "results/rtl_v2/4ns/results.json").read_text())
    assert reference["interval_cycles"] == v2["simulation"]["interval_cycles"]
    assert reference["lut"] == v2["utilization"]["CLB LUTs"]["used"]
    small, first = designs["v2_resources_latency"], designs["v2_resources"]
    assert all(small[key] <= reference[key] for key in ("lut", "bram36", "dsp"))
    assert small["fps"] == first["fps"] and small["latency_us"] < first["latency_us"]
    assert designs["v2_throughput_equal"]["relative_to_reference"]["throughput"] >= 1
    assert designs["v2_throughput_narrow_latency"]["widest_stream_bytes"] <= 512
    # The files that are built must be the designs that were estimated.
    for name in ("v2_resources_latency", "v2_resources_fast", "v2_throughput_equal", "v2_throughput_narrow_latency"):
        config = json.loads((ROOT / "finn/configs" / name / "folding.json").read_text())
        for node, layer in enumerate(("conv1", "conv2", "conv3", "fc1", "fc2")):
            unit = config[f"MVAU_rtl_{node}"]
            memory = "BRAM" if unit["ram_style"] == "block" else "LUT"
            assert designs[name][layer] == f"{unit['PE']}x{unit['SIMD']} {memory}"
        assert float((ROOT / "finn/configs" / name / "clock_ns").read_text()) == designs[name]["clock_ns"]


def test_final_configuration_is_the_fast_folding_with_other_memories_and_clock():
    fast, final = (json.loads((ROOT / "finn/configs" / name / "folding.json").read_text()) for name in ("v2_throughput_equal", "v2_throughput_optimized"))
    fast["MVAU_rtl_1"]["ram_style"] = "distributed"
    assert final == fast
    v2 = json.loads((ROOT / "results/rtl_v2/4ns/results.json").read_text())
    cycles = json.loads((ROOT / "results/finn/estimates/v2_candidates.json").read_text())["designs"]["v2_throughput_equal"]["initiation_interval"]
    period = float((ROOT / "finn/configs/v2_throughput_optimized/clock_ns").read_text())
    assert cycles * period <= v2["simulation"]["interval_cycles"] * 1000 / v2["clock_mhz"]
