"""Nsight Compute kernel metrics for a GPU Roofline of the benchmarked models.

    python -m gpu.ncu_profile --output results/gpu/ncu

Runs one `ncu` session per checkpoint and batch size from the benchmark config.
Each session warms the model up unprofiled, then profiles every CUDA kernel of
one forward batch. NVTX ranges around the model stages attribute kernels to
layers. Writes the `.ncu-rep` reports, `results.json` and `roofline.png`.

Profiling replays each kernel with clocks locked to base and caches flushed, so
kernel times are longer than in `gpu.benchmark` and must not be used as latency.
Use them only for operational intensity and achieved FLOP/s.
"""

import argparse
import csv
import io
import json
import re
import shutil
import statistics
import subprocess
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
# Short names for the collected ncu metrics. The peak and clock metrics follow
# the definitions in Nsight Compute's own FP32 Roofline section.
METRICS = {
    "duration": "gpu__time_duration.sum",
    "ffma": "sm__sass_thread_inst_executed_op_ffma_pred_on.sum",
    "fadd": "sm__sass_thread_inst_executed_op_fadd_pred_on.sum",
    "fmul": "sm__sass_thread_inst_executed_op_fmul_pred_on.sum",
    "tensor_instructions": "sm__inst_executed_pipe_tensor.sum",
    "dram_read": "dram__bytes_read.sum",
    "dram_write": "dram__bytes_write.sum",
    "l2_bytes": "lts__t_bytes.sum",
    "ffma_peak_per_cycle": "sm__sass_thread_inst_executed_op_ffma_pred_on.sum.peak_sustained",
    "sm_clock": "sm__cycles_elapsed.avg.per_second",
    "dram_peak_bytes_per_cycle": "dram__bytes.sum.peak_sustained",
    "dram_clock": "dram__cycles_elapsed.avg.per_second",
}
NCU_OPTIONS = ["--profile-from-start", "off", "--nvtx", "--clock-control", "base", "--cache-control", "all"]
CONVENTIONS = {
    "scope": "every CUDA kernel of one forward batch after warm-up; kernels attributed to the innermost NVTX stage range",
    "flops": "FP32 thread instructions with all predicates true: 2 x FFMA + FADD + FMUL; tensor-pipe instructions are reported separately",
    "traffic": "DRAM bytes read + written per kernel, with caches flushed before each kernel replay (cold-cache traffic)",
    "intensity": "FP32 FLOPs / DRAM bytes",
    "clocks": "locked to base by ncu; peaks and times refer to base clocks, not the boost clocks of gpu.benchmark",
    "peaks": "FP32 peak = 2 x FFMA peak per cycle x SM clock; DRAM peak = peak bytes per cycle x DRAM clock (median over kernels)",
    "analytic_ops": "2 x MACs of conv and FC layers x batch size, as in gpu.benchmark",
}
TIME_UNITS = {"nsecond": 1e-9, "ns": 1e-9, "usecond": 1e-6, "us": 1e-6, "msecond": 1e-3, "ms": 1e-3, "second": 1.0, "s": 1.0}
SCALE = {"": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}


def to_base(value, unit):
    """Convert one ncu value to bytes, seconds, counts or cycles per second."""
    number = float(value.replace(",", ""))
    if unit in TIME_UNITS:
        return number * TIME_UNITS[unit]
    if "/" in unit:
        # Rates per time unit become per second; per-cycle peaks stay per cycle.
        numerator, denominator = unit.split("/")
        return to_base(value, numerator) / TIME_UNITS.get(denominator, 1.0)
    match = re.fullmatch(r"([kKMGT]?)(byte|inst|cycle|hz|Hz|)", unit)
    if match is None:
        raise ValueError(f"Unknown ncu unit {unit!r}")
    return number * SCALE[match.group(1)]


def export_csv(ncu, report, *options):
    """Rows of the report's raw page: (header, units, data rows)."""
    command = [ncu, "--import", str(report), "--csv", "--page", "raw", "--print-units", "base", *options]
    text = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    rows = list(csv.reader(io.StringIO(text)))
    start = next(index for index, row in enumerate(rows) if row and row[0] == "ID")
    return rows[start], rows[start + 1], rows[start + 2 :]


def read_report(ncu, report, stage_names):
    """Per-kernel metrics in launch order, each tagged with its model stage."""
    header, units, rows = export_csv(ncu, report, "--print-kernel-base", "function")
    # The same report renamed by NVTX range gives each kernel's innermost stage.
    _, _, renamed = export_csv(ncu, report, "--print-kernel-base", "function", "--print-nvtx-rename", "kernel")
    column = {name: header.index(name) for name in ("ID", "Kernel Name", *METRICS.values())}
    stage_by_id = {}
    for row in renamed:
        label = re.split(r"[@/]", row[column["Kernel Name"]])[-1]
        stage_by_id[row[column["ID"]]] = label if label in stage_names else "other"
    if not set(stage_by_id.values()) & stage_names:
        names = sorted({row[column["Kernel Name"]] for row in renamed})[:5]
        raise RuntimeError(f"No kernel of {report} was attributed to a model stage; NVTX-renamed names: {names}")
    kernels = []
    for row in rows:
        kernel = {"id": int(row[column["ID"]]), "name": row[column["Kernel Name"]], "stage": stage_by_id[row[column["ID"]]]}
        for key, metric in METRICS.items():
            kernel[key] = to_base(row[column[metric]], units[column[metric]])
        kernel["flops"] = 2 * kernel["ffma"] + kernel["fadd"] + kernel["fmul"]
        kernel["dram_bytes"] = kernel["dram_read"] + kernel["dram_write"]
        kernels.append(kernel)
    if not kernels:
        raise RuntimeError(f"{report} contains no kernels")
    return kernels


def summarize_group(kernels, analytic_ops=None):
    seconds = sum(kernel["duration"] for kernel in kernels)
    flops = sum(kernel["flops"] for kernel in kernels)
    dram = sum(kernel["dram_bytes"] for kernel in kernels)
    summary = {
        "kernels": len(kernels),
        "seconds": seconds,
        "flops": flops,
        "dram_bytes": dram,
        "l2_bytes": sum(kernel["l2_bytes"] for kernel in kernels),
        "tensor_instructions": sum(kernel["tensor_instructions"] for kernel in kernels),
        "intensity_flop_per_byte": flops / dram if dram else None,
        "achieved_gflops": flops / seconds / 1e9 if seconds else None,
        "achieved_dram_gbps": dram / seconds / 1e9 if seconds else None,
    }
    if analytic_ops is not None:
        summary["analytic_ops"] = analytic_ops
        summary["measured_to_analytic_ops"] = flops / analytic_ops
    return summary


def summarize_run(kernels, analytic_ops):
    """Peaks, per-layer and whole-forward Roofline coordinates for one setting."""
    peak_flops = statistics.median(2 * k["ffma_peak_per_cycle"] * k["sm_clock"] for k in kernels)
    peak_bandwidth = statistics.median(k["dram_peak_bytes_per_cycle"] * k["dram_clock"] for k in kernels)
    by_stage = defaultdict(list)
    for kernel in kernels:
        # Only conv and FC stages are reported individually; BN, ReLU, pooling,
        # quantizers and kernels outside any stage are grouped as "other".
        by_stage[kernel["stage"] if kernel["stage"] in analytic_ops else "other"].append(kernel)
    layers = {stage: summarize_group(group, analytic_ops.get(stage)) for stage, group in by_stage.items()}
    return {
        "peaks": {
            "fp32_gflops": peak_flops / 1e9,
            "dram_gbps": peak_bandwidth / 1e9,
            "ridge_flop_per_byte": peak_flops / peak_bandwidth,
            "sm_clock_mhz": statistics.median(k["sm_clock"] for k in kernels) / 1e6,
            "dram_clock_mhz": statistics.median(k["dram_clock"] for k in kernels) / 1e6,
        },
        "forward": summarize_group(kernels, sum(analytic_ops.values())),
        "layers": layers,
        "kernels": kernels,
    }


def run_target(args):
    """Executed under ncu: warm up, then profile one forward batch."""
    import torch

    from gpu.benchmark import model_stages, warm_up
    from model.data import build_cifar10_datasets
    from model.evaluate import load_model

    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    device = torch.device(config["device"])
    torch.cuda.set_device(device)
    torch.backends.cudnn.allow_tf32 = torch.backends.cuda.matmul.allow_tf32 = config["allow_tf32"]
    torch.backends.cudnn.benchmark = config["cudnn_benchmark"]
    model, checkpoint = load_model(ROOT / config["checkpoints"][args.target], device)
    dataset = build_cifar10_datasets(ROOT / config["data_root"], config=checkpoint["data_config"], seed=checkpoint["training_config"]["seed"])["test"]
    images = torch.stack([dataset[index][0] for index in range(args.batch_size)]).to(device)
    with torch.inference_mode():
        warm_up(model, images, args.batch_size, config["warmup_batches"], 0)
        # Hooks return None: a returned value would replace the module's input or output.
        def push(name):
            def hook(*_):
                torch.cuda.nvtx.range_push(name)

            return hook

        def pop(*_):
            torch.cuda.nvtx.range_pop()

        for name, module in model_stages(model):
            module.register_forward_pre_hook(push(name))
            module.register_forward_hook(pop)
        torch.cuda.synchronize()
        torch.cuda.cudart().cudaProfilerStart()
        torch.cuda.nvtx.range_push("forward")
        model(images)
        torch.cuda.nvtx.range_pop()
        torch.cuda.synchronize()
        torch.cuda.cudart().cudaProfilerStop()


def plot_roofline(results, path):
    from gpu.plot import LAYER_SEGMENTS, STYLE, run_label

    runs = results["runs"]
    with plt.rc_context(STYLE):
        columns = 2 if len(runs) > 1 else 1
        rows = -(-len(runs) // columns)
        figure, axes = plt.subplots(rows, columns, figsize=(10, 3.8 * rows + 0.6), sharex=True, sharey=True, layout="constrained", squeeze=False)
        points = [s for run in runs for s in (run["forward"], *run["layers"].values()) if s["intensity_flop_per_byte"] and s["achieved_gflops"]]
        x_low = min(p["intensity_flop_per_byte"] for p in points) / 3
        x_high = max(max(p["intensity_flop_per_byte"] for p in points), max(r["peaks"]["ridge_flop_per_byte"] for r in runs)) * 5
        for axis, run in zip(axes.flat, runs, strict=False):
            peaks = run["peaks"]
            x = np.geomspace(x_low, x_high, 200)
            axis.plot(x, np.minimum(peaks["fp32_gflops"], peaks["dram_gbps"] * x), color="#191919", linewidth=1.5)
            axis.annotate(f"FP32 peak {peaks['fp32_gflops']:.0f} GFLOP/s", (x_high, peaks["fp32_gflops"]), xytext=(-4, 4), textcoords="offset points", ha="right", fontsize=8)
            axis.annotate(f"DRAM {peaks['dram_gbps']:.0f} GB/s", (x_low, peaks["dram_gbps"] * x_low), xytext=(4, 6), textcoords="offset points", fontsize=8, rotation=30, rotation_mode="anchor")
            for stage, summary in run["layers"].items():
                if summary["intensity_flop_per_byte"] and summary["achieved_gflops"]:
                    name, color = LAYER_SEGMENTS.get(stage, LAYER_SEGMENTS["other"])
                    axis.scatter(summary["intensity_flop_per_byte"], summary["achieved_gflops"], s=50, color=color, edgecolor="#191919", linewidth=0.6, label=name, zorder=3)
            forward = run["forward"]
            axis.scatter(forward["intensity_flop_per_byte"], forward["achieved_gflops"], s=110, marker="*", color="#191919", label="whole forward", zorder=4)
            axis.set(xscale="log", yscale="log", title=f"{run_label(run)}: {forward['achieved_gflops']:.1f} GFLOP/s, {forward['kernels']} kernels")
        for axis in axes[-1]:
            axis.set_xlabel("Operational intensity (FP32 FLOP / DRAM byte)")
        for axis in axes[:, 0]:
            axis.set_ylabel("Achieved FP32 GFLOP/s")
        for axis in axes.flat[len(runs) :]:
            axis.set_visible(False)
        handles = {label: handle for axis in axes.flat for handle, label in zip(*axis.get_legend_handles_labels(), strict=True)}
        figure.legend(handles.values(), handles.keys(), loc="outside lower center", ncols=len(handles), fontsize=8)
        gpu = results["environment"]["gpu"]["name"]
        figure.suptitle(f"Roofline from Nsight Compute on {gpu} (base clocks, cold caches, one forward batch)", x=0.01, ha="left", fontsize=11)
        figure.savefig(path, dpi=160)
        plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", type=Path, default=ROOT / "configs" / "gpu_benchmark.yaml")
    parser.add_argument("--output", type=Path, help="New directory for the reports, results.json and roofline.png.")
    parser.add_argument("--ncu", default=shutil.which("ncu") or "/usr/local/cuda/bin/ncu", help="Nsight Compute CLI.")
    # Internal: the workload that each ncu session launches.
    parser.add_argument("--target", help=argparse.SUPPRESS)
    parser.add_argument("--batch-size", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.target:
        run_target(args)
        return
    if args.output is None:
        parser.error("--output is required")
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("Choose a new output directory to preserve previous results.")
    if not Path(args.ncu).exists() and shutil.which(args.ncu) is None:
        parser.error(f"Nsight Compute CLI not found: {args.ncu}")

    import pynvml as nvml
    import torch

    from gpu.benchmark import count_macs, describe_environment, model_stages
    from model.evaluate import load_model

    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    device = torch.device(config["device"])
    nvml.nvmlInit()
    handle = nvml.nvmlDeviceGetHandleByUUID(f"GPU-{torch.cuda.get_device_properties(device).uuid}")
    version = subprocess.run([args.ncu, "--version"], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1]
    results = {
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "command": sys.argv,
        "config": config,
        "ncu": {"version": version, "options": NCU_OPTIONS, "metrics": METRICS},
        "environment": describe_environment(nvml, handle, device),
        "conventions": CONVENTIONS,
        "runs": [],
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for name, relative in config["checkpoints"].items():
        model, _ = load_model(ROOT / relative, device)
        macs = count_macs(model)
        stage_names = {stage for stage, _ in model_stages(model)}
        del model
        torch.cuda.empty_cache()
        for batch_size in config["batch_sizes"]:
            report = args.output / f"{name}-batch{batch_size}.ncu-rep"
            workload = [sys.executable, "-m", "gpu.ncu_profile", "--config", str(args.config.resolve()), "--target", name, "--batch-size", str(batch_size)]
            command = [args.ncu, *NCU_OPTIONS, "--metrics", ",".join(METRICS.values()), "--force-overwrite", "--export", str(report), *workload]
            print(f"{name} batch {batch_size}: profiling", flush=True)
            completed = subprocess.run(command, check=False, cwd=ROOT, capture_output=True, text=True)
            # ncu can exit 0 after a profiling error, so check its log and the report.
            if completed.returncode != 0 or "==ERROR==" in completed.stdout + completed.stderr or not report.exists():
                sys.exit(f"ncu failed for {name} batch {batch_size}:\n{completed.stdout}\n{completed.stderr}")
            kernels = read_report(args.ncu, report, stage_names)
            analytic = {layer: 2 * value * batch_size for layer, value in macs.items()}
            run = {"model": name, "batch_size": batch_size, "report": report.name, **summarize_run(kernels, analytic)}
            results["runs"].append(run)
            forward = run["forward"]
            print(
                f"{name} batch {batch_size}: {forward['kernels']} kernels, {forward['intensity_flop_per_byte']:.2f} FLOP/B, "
                f"{forward['achieved_gflops']:.1f} GFLOP/s, measured/analytic FLOPs {forward['measured_to_analytic_ops']:.2f}",
                flush=True,
            )
            (args.output / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    plot_roofline(results, args.output / "roofline.png")
    print(args.output / "results.json")
    print(args.output / "roofline.png")


if __name__ == "__main__":
    main()
