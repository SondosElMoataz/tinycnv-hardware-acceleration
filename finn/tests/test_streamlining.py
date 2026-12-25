"""TinyCNV through FINN's real conversion steps. Run in the FINN container: finn/run.sh test"""

import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("finn.builder.build_dataflow", reason="needs the FINN environment")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "flow"))

import tinycnv_graph as graph
from finn.builder.build_dataflow import resolve_build_steps
from finn.builder.build_dataflow_config import DataflowBuildConfig
from qonnx.core.modelwrapper import ModelWrapper

import build


@pytest.fixture(scope="module")
def models(tmp_path_factory):
    """The graph after each step up to the hardware graph; the build steps assert on every mismatch."""
    output = tmp_path_factory.mktemp("build")
    steps = build.ESTIMATE_STEPS[: build.ESTIMATE_STEPS.index(build.step_check_hw_graph) + 1]
    cfg = DataflowBuildConfig(output_dir=str(output), synth_clk_period_ns=10.0, generate_outputs=[], fpga_part="xczu9eg-ffvb1156-2-e", standalone_thresholds=True, steps=steps)
    cfg.golden_images = 2
    model, result = ModelWrapper(str(build.MODEL)), {}
    for step in resolve_build_steps(cfg):
        model = step(model, cfg)
        result[step.__name__] = ModelWrapper(model.model, make_deepcopy=True)
    return result


def test_no_scaling_is_left_in_hardware(models):
    model = models["step_check_hw_graph"]
    assert model.get_tensor_datatype(model.graph.input[0].name).name == "UINT8"
    assert model.get_tensor_datatype(model.graph.output[0].name).is_integer()
    # The first transpose converts the NCHW image on the host; everything else is a FINN layer.
    kinds = [n.op_type for n in model.graph.node]
    assert kinds[0] == "Transpose"
    assert not {"Mul", "Add", "Transpose", "Flatten", "Reshape"} & set(kinds[1:])


def test_flatten_reorders_fc1(models):
    model = models["step_check_hw_graph"]
    assert not any(graph.parameter_mismatches(model, build.HW, channels_last_fc1=True).values())
    # The CHW order would be wrong here, and the check has to notice it.
    wrong = graph.parameter_mismatches(model, build.HW, channels_last_fc1=False)
    assert wrong["fc1_weights"] > 0
    assert not any(count for name, count in wrong.items() if name != "fc1_weights")


def test_checks_detect_a_changed_threshold(models):
    model = ModelWrapper(models["step_check_streamlined"].model, make_deepcopy=True)
    node = model.get_nodes_by_op_type("MultiThreshold")[0]
    thresholds = model.get_initializer(node.input[1]).copy()
    thresholds[0, 7] += 1
    model.set_initializer(node.input[1], thresholds)
    assert graph.parameter_mismatches(model, build.HW, channels_last_fc1=False)["conv1_thresholds"] == 1


def test_failed_simulation_stops_the_build(tmp_path):
    np.save(tmp_path / "input.npy", np.zeros((2, 1)))
    cfg = DataflowBuildConfig(output_dir=str(tmp_path), synth_clk_period_ns=10.0, generate_outputs=[], verify_input_npy=str(tmp_path / "input.npy"))
    cfg.verify_steps = [build.VerificationStepType.STITCHED_IP_RTLSIM]
    results = tmp_path / "verification_output"
    results.mkdir()
    (results / "verify_stitched_ip_rtlsim_0_SUCCESS.npy").touch()
    with pytest.raises(AssertionError, match="1 of 2"):
        build.step_require_verification(None, cfg)
    (results / "verify_stitched_ip_rtlsim_1_FAIL.npy").touch()
    with pytest.raises(AssertionError, match="FAIL"):
        build.step_require_verification(None, cfg)
    (results / "verify_stitched_ip_rtlsim_1_FAIL.npy").rename(results / "verify_stitched_ip_rtlsim_1_SUCCESS.npy")
    build.step_require_verification(None, cfg)


def test_resume_starts_after_the_last_unbroken_checkpoint(tmp_path):
    names = ["a", "b", "c"]
    (tmp_path / "intermediate_models").mkdir()
    assert build.first_missing_step(tmp_path, names) == 0
    (tmp_path / "intermediate_models/a.onnx").touch()
    (tmp_path / "intermediate_models/c.onnx").touch()
    assert build.first_missing_step(tmp_path, names) == 1
