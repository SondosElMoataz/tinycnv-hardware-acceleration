"""Build one TinyCNV folding with FINN, one checkpoint per step. Runs in the FINN container.

    python finn/flow/build.py --config finn/configs/<name> --output build/finn/<name> --stage estimate
    python finn/flow/build.py --config finn/configs/<name> --output build/finn/<name> --stage hardware --resume

Stages:
    estimate   graph conversion, parameter and golden-vector checks, analytical reports; no Xilinx tools
    hardware   the same, then C++ simulation, FIFO sizing, IP generation, stitched-IP RTL simulation
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import tinycnv_graph as graph
from finn.builder.build_dataflow import build_dataflow_cfg
from finn.builder.build_dataflow_config import (
    DataflowBuildConfig,
    DataflowOutputType,
    VerificationStepType,
)
from finn.core.onnx_exec import execute_onnx
from qonnx.transformation.general import GiveUniqueNodeNames

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "artifacts/seed42-v1/qonnx/tinycnv_w4a4.onnx"
HW = ROOT / "artifacts/seed42-v1/hw"


def pins(config=None):
    """Pinned versions, with the clock of a configuration; the driver passes the tool release actually selected."""
    lines = (ROOT / "finn/versions.env").read_text().splitlines()
    values = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
    if config and (config / "clock_ns").is_file():
        values["CLOCK_NS"] = (config / "clock_ns").read_text().strip()
    values["XILINX_VERSION"] = os.environ.get("XILINX_VERSION", values["XILINX_VERSION"])
    return values


def require_equal(mismatches, what):
    print(what, mismatches)
    if any(mismatches.values()):
        raise AssertionError(f"{what}: differs from the integer reference: {mismatches}")


def step_integer_input(model, cfg):
    return graph.use_integer_input(model)


def step_detach_logit_scale(model, cfg):
    scale = graph.detach_logit_scale(model)
    expected = json.loads((HW / "manifest.json").read_text())["logit_scale"]
    if not np.isclose(scale, expected, rtol=1e-6):
        raise AssertionError(f"Logit scale {scale}, expected {expected}")
    model = model.transform(GiveUniqueNodeNames())
    graph.write_report(Path(cfg.output_dir) / "report/logit_scale.json", {"logit_scale": scale})
    return model


def step_check_streamlined(model, cfg):
    """Every parameter, and every sum and code on golden images, against the integer reference."""
    report = {"parameters": graph.parameter_mismatches(model, HW, channels_last_fc1=False), "images": {}}
    require_equal(report["parameters"], "streamlined parameters")
    for index in range(cfg.golden_images):
        pixels, trace = graph.load_golden(HW, index)
        context = execute_onnx(model, {model.graph.input[0].name: pixels.astype(np.float32)}, return_full_exec_context=True)
        report["images"][index] = graph.trace_mismatches(model, context, trace)
        require_equal(report["images"][index], f"streamlined image {index}")
    graph.write_report(Path(cfg.output_dir) / "report/check_streamlined.json", report)
    return model


def step_check_hw_graph(model, cfg):
    """Parameters and logits after the flatten has been absorbed into the FC1 weights."""
    report = {"parameters": graph.parameter_mismatches(model, HW, channels_last_fc1=True), "logits": {}}
    require_equal(report["parameters"], "hardware-graph parameters")
    for index in range(cfg.golden_images):
        pixels, trace = graph.load_golden(HW, index)
        logits = execute_onnx(model, {model.graph.input[0].name: pixels.astype(np.float32)})[model.graph.output[0].name]
        report["logits"][index] = int((logits.reshape(-1) != trace["fc2"][0]).sum())
    require_equal(report["logits"], "hardware-graph logits")
    graph.write_report(Path(cfg.output_dir) / "report/check_hw_graph.json", report)
    return model


def step_check_final_parameters(model, cfg):
    """Parameters after FINN rounds the thresholds and narrows the datatypes."""
    report = graph.parameter_mismatches(model, HW, channels_last_fc1=True)
    require_equal(report, "final parameters")
    graph.write_report(Path(cfg.output_dir) / "report/check_final_parameters.json", report)
    return model


def step_require_verification(model, cfg):
    """FINN only prints FAIL when a simulation disagrees; stop the build instead."""
    outputs = [p.name for p in (Path(cfg.output_dir) / "verification_output").glob("verify_*")]
    failed = sorted(name for name in outputs if "FAIL" in name)
    expected = len(np.load(cfg.verify_input_npy))
    for step in cfg.verify_steps:
        passed = sum(name.startswith(f"verify_{step.value}_") and "SUCCESS" in name for name in outputs)
        if passed != expected:
            failed.append(f"{step.value}: {passed} of {expected} images passed")
    if failed:
        raise AssertionError(f"Simulation differs from the integer logits: {failed}")
    return model


# The order of FINN's default phases, listed step by step so that every step can be resumed.
ESTIMATE_STEPS = [
    step_integer_input,
    "step_qonnx_to_finn",
    "step_tidy_up",
    "step_streamline",
    step_detach_logit_scale,
    step_check_streamlined,
    "step_convert_to_hw",
    step_check_hw_graph,
    "step_create_dataflow_partition",
    "step_specialize_layers",
    "step_apply_folding_config",
    "step_minimize_bit_width",
    step_check_final_parameters,
    "step_generate_estimate_reports",
]
HARDWARE_STEPS = ESTIMATE_STEPS[:-1] + [
    "step_set_fifo_depths",
    "step_generate_estimate_reports",
    "step_hw_codegen",
    "step_hw_ipgen",
    "step_create_stitched_ip",
    step_require_verification,
    "step_measure_rtlsim_performance",
]


def step_name(step):
    return step if isinstance(step, str) else step.__name__


def fingerprint(config, stage, images):
    """Hash of everything that determines the result, so a resumed build cannot mix inputs."""
    digest = hashlib.sha256(f"{stage} {images}".encode())
    digest.update(json.dumps(pins(config), sort_keys=True).encode())
    inputs = [MODEL, HW / "manifest.json", Path(__file__), Path(graph.__file__), config / "folding.json", config / "specialize.json"]
    for path in inputs:
        digest.update(path.read_bytes())
    return digest.hexdigest()


def first_missing_step(output, names):
    """Resume after the last step of the unbroken run of checkpoints."""
    for i, name in enumerate(names):
        if not (output / "intermediate_models" / f"{name}.onnx").is_file():
            return i
    return len(names)


def write_verification_io(output, images):
    pixels, logits = zip(*((p, t["fc2"][0]) for p, t in (graph.load_golden(HW, i) for i in range(images))))
    np.save(output / "input.npy", np.concatenate(pixels).astype(np.float32))
    np.save(output / "expected.npy", np.stack(logits).astype(np.float32))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", type=Path, required=True, help="Directory with folding.json and specialize.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stage", choices=["estimate", "hardware"], required=True)
    parser.add_argument("--images", type=int, default=2, help="Golden images per check (at most 16)")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    output = (args.output / args.stage).resolve()
    steps = ESTIMATE_STEPS if args.stage == "estimate" else HARDWARE_STEPS
    names = [step_name(s) for s in steps]
    identity = {"fingerprint": fingerprint(args.config, args.stage, args.images), "stage": args.stage, "config": args.config.name, "steps": names, "pins": pins(args.config)}
    record = output / "build.json"
    start = None
    if record.exists():
        if not args.resume:
            parser.error(f"{output} already holds a build; use --resume or another --output")
        if json.loads(record.read_text())["fingerprint"] != identity["fingerprint"]:
            parser.error(f"The inputs changed since {output} was built; use another --output")
        done = first_missing_step(output, names)
        if done == len(names):
            print("All steps are already complete")
            return
        start = names[done] if done else None
        print(f"Resuming at {names[done]} ({done}/{len(names)} steps complete)")
    output.mkdir(parents=True, exist_ok=True)
    graph.write_report(record, identity)
    write_verification_io(output, args.images)

    hardware = args.stage == "hardware"
    outputs = [DataflowOutputType.ESTIMATE_REPORTS]
    verify = []
    if hardware:
        outputs += [DataflowOutputType.STITCHED_IP, DataflowOutputType.RTLSIM_PERFORMANCE]
        verify = [VerificationStepType.FOLDED_HLS_CPPSIM, VerificationStepType.STITCHED_IP_RTLSIM]
        # Outputs of an interrupted attempt would otherwise count as results of this one.
        if start is None or names.index(start) <= names.index("step_create_stitched_ip"):
            for old in (output / "verification_output").glob("verify_stitched_ip_rtlsim_*"):
                old.unlink()
    cfg = DataflowBuildConfig(
        output_dir=str(output),
        fpga_part=identity["pins"]["FPGA_PART"],
        synth_clk_period_ns=float(identity["pins"]["CLOCK_NS"]),
        generate_outputs=outputs,
        steps=steps,
        start_step=start,
        folding_config_file=str((args.config / "folding.json").resolve()),
        specialize_layers_config_file=str((args.config / "specialize.json").resolve()),
        standalone_thresholds=True,
        verify_steps=verify or None,
        verify_input_npy=str(output / "input.npy"),
        verify_expected_output_npy=str(output / "expected.npy"),
        rtlsim_batch_size=10,  # several more images than the pipeline holds, so that the last interval is settled
        enable_build_pdb_debug=False,
    )
    cfg.golden_images = args.images
    begin = time.time()
    status = build_dataflow_cfg(str(MODEL), cfg)
    print(f"{args.stage} {'finished' if status == 0 else 'FAILED'} after {time.time() - begin:.0f} s; log: {output / 'build_dataflow.log'}")
    sys.exit(0 if status == 0 else 1)


if __name__ == "__main__":
    main()
