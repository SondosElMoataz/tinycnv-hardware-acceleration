"""GPU inference benchmark of the TinyCNV checkpoints on the CIFAR-10 test set.

Records accuracy, latency, throughput, board power and energy, VRAM, per-layer time
and the executed CUDA kernels for each checkpoint and batch size. Each batch is
synchronized before the next, so latency is request-response time.

W4A4 runs as Brevitas fake quantization on FP32 kernels: its accuracy is W4A4, its
timing and power are not native 4-bit execution.
"""

import argparse
import hashlib
import importlib.metadata
import itertools
import json
import math
import platform
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import pynvml as nvml
import torch
import yaml
from torch import nn
from torch.profiler import ProfilerActivity, profile
from tqdm import tqdm

from gpu import nvidia_smi, nvidia_tools, zeus
from gpu.plot import CONV_LAYERS, FC_LAYERS, plot_results
from model.data import build_cifar10_datasets
from model.evaluate import load_model

ROOT = Path(__file__).resolve().parents[1]
POWER_METHODS = {"nvml": nvidia_tools.measure, "smi": nvidia_smi.measure, "zeus": zeus.measure}
PACKAGES = ("torch", "torchvision", "brevitas", "numpy", "nvidia-ml-py")
# Ops count only conv/FC MACs: BN folds into weights or thresholds at inference,
# ReLU/pooling/quantizers are cheap elementwise steps (~2% of TinyCNV's work).
CONVENTIONS = {
    "latency": "CUDA events per batch, synchronized before the next batch; per-image latency is batch latency / batch size (full batches only)",
    "throughput": "test images / CUDA-event span of one full pass, including the partial last batch",
    "power": "GPU board power over all timed passes of a setting (board level, not chip only)",
    "energy_per_image": "board energy over the measurement window / images timed",
    "ops": "2 x MACs of conv and FC layers per image; BN, ReLU, pooling and quantizers excluded",
    "layer_times": "hook-recorded CUDA events in a separate pass; hooks add overhead",
}


def count_macs(model):
    """Multiply-accumulates per image of each Conv2d and Linear layer."""
    macs = {}
    names = {module: name.rsplit(".", 1)[-1] for name, module in model.named_modules() if isinstance(module, (nn.Conv2d, nn.Linear))}

    def record(module, inputs, output):
        fan_in = module.in_channels // module.groups * math.prod(module.kernel_size) if isinstance(module, nn.Conv2d) else module.in_features
        macs[names[module]] = output[0].numel() * fan_in

    handles = [module.register_forward_hook(record) for module in names]
    with torch.no_grad():
        model(torch.zeros(1, *model.config["architecture"]["input_shape"], device=next(model.parameters()).device))
    for handle in handles:
        handle.remove()
    return macs


def summarize(values):
    ordered = sorted(values)
    return {
        "mean": statistics.fmean(ordered),
        "median": statistics.median(ordered),
        "p95": ordered[math.ceil(0.95 * len(ordered)) - 1],  # nearest rank
        "min": ordered[0],
        "max": ordered[-1],
        "std": statistics.pstdev(ordered),
        "count": len(ordered),
    }


def full_batches(images, batch_size, count=None):
    """Yield `count` full batches (endlessly if None), cycling over the data."""
    available = len(images) // batch_size
    for index in itertools.count() if count is None else range(count):
        yield images[(index % available) * batch_size : (index % available + 1) * batch_size]


def warm_up(model, images, batch_size, batches, seconds):
    """Run at least `batches` batches and at least `seconds` of wall time.

    A fixed batch count alone ends in milliseconds at large batch sizes, before
    clocks and board power reach steady state.
    """
    start = time.perf_counter()
    for count, batch in enumerate(full_batches(images, batch_size)):
        if count >= batches and time.perf_counter() - start >= seconds:
            return
        model(batch)


def timed_pass(model, images, labels, batch_size):
    """Return full-batch times (ms), whole-pass time (ms) and correct predictions."""
    events, predictions = [], []
    for begin in range(0, len(images), batch_size):
        start, end = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
        start.record()
        batch = images[begin : begin + batch_size]
        logits = model(batch)
        end.record()
        end.synchronize()
        events.append((start, end, len(batch)))
        predictions.append(logits.argmax(dim=1))
    batch_ms = [start.elapsed_time(end) for start, end, size in events if size == batch_size]
    correct = (torch.cat(predictions).cpu() == labels).sum().item()
    return batch_ms, events[0][0].elapsed_time(events[-1][1]), correct


def model_stages(model):
    """Top-level stages in execution order: the feature extractor's children, then the head."""
    return [*model.features.named_children(), *((name, module) for name, module in model.named_children() if name != "features")]


def profile_layers(model, images, batch_size, batches):
    """Mean CUDA time per batch of each top-level stage."""
    stages = model_stages(model)
    starts, ends, handles, totals = defaultdict(list), defaultdict(list), [], []

    def record(events):
        def hook(*_):
            event = torch.cuda.Event(enable_timing=True)
            event.record()
            events.append(event)
        return hook

    for name, module in stages:
        handles += [module.register_forward_pre_hook(record(starts[name])), module.register_forward_hook(record(ends[name]))]
    for batch in full_batches(images, batch_size, batches):
        start, end = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
        start.record()
        model(batch)
        end.record()
        end.synchronize()
        totals.append(start.elapsed_time(end))
    for handle in handles:
        handle.remove()
    layers = {name: statistics.fmean(s.elapsed_time(e) for s, e in zip(starts[name], ends[name], strict=True)) for name, _ in stages}
    # Kernel-launch gaps between stages are not attributed to any stage.
    layers["unattributed"] = statistics.fmean(totals) - sum(layers.values())
    return layers


def profile_kernels(model, images, batch_size, batches):
    """CUDA kernels executed per batch, sorted by device time."""
    with profile(activities=[ProfilerActivity.CUDA]) as profiler:
        for batch in full_batches(images, batch_size, batches):
            model(batch)
            torch.cuda.synchronize()
    kernels = [
        {"name": event.key, "calls_per_batch": event.count / batches, "device_us_per_batch": event.self_device_time_total / batches}
        for event in profiler.key_averages()
        if event.device_type == torch.autograd.DeviceType.CUDA
    ]
    return sorted(kernels, key=lambda kernel: -kernel["device_us_per_batch"])


def benchmark_run(model, images, labels, batch_size, config, measure):
    """`images` are already on the GPU, so timing excludes host-to-device copies."""
    with torch.inference_mode():
        warm_up(model, images, batch_size, config["warmup_batches"], config["warmup_seconds"])
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        passes = []
        with measure() as power, tqdm(desc="timed passes", unit="pass", leave=False) as progress:
            # Extra passes keep the power window long enough for NVML averaging.
            while len(passes) < config["repetitions"] or sum(p[1] for p in passes) / 1000 < config["min_measurement_seconds"]:
                passes.append(timed_pass(model, images, labels, batch_size))
                progress.update()
        memory = {"max_allocated_mib": torch.cuda.max_memory_allocated() / 2**20, "max_reserved_mib": torch.cuda.max_memory_reserved() / 2**20}
        layers = profile_layers(model, images, batch_size, config["layer_profile_batches"])
        kernels = profile_kernels(model, images, batch_size, config["kernel_profile_batches"])
    batch_ms = [ms for pass_ms, _, _ in passes for ms in pass_ms]
    images_timed = len(images) * len(passes)
    macs = count_macs(model)
    ops = 2 * sum(macs.values())
    forward = sum(layers.values())
    conv = sum(layers[name] for name in CONV_LAYERS) / forward
    conv_fc = conv + sum(layers[name] for name in FC_LAYERS) / forward
    return {
        "batch_size": batch_size,
        "images": len(images),
        "repetitions": len(passes),
        "accuracy": passes[0][2] / len(images),
        "correct_per_repetition": [correct for _, _, correct in passes],
        "latency_ms_per_batch": summarize(batch_ms),
        "latency_ms_per_image": summarize([ms / batch_size for ms in batch_ms]),
        "throughput_fps": summarize([len(images) * 1000 / total for _, total, _ in passes]),
        "timed_seconds": sum(total for _, total, _ in passes) / 1000,
        "power": power,
        "energy_mj_per_image": power["energy_j"] * 1000 / images_timed,
        "macs_per_image": macs,
        "ops_per_image": ops,
        "gops_per_watt": ops * images_timed / 1e9 / power["energy_j"],
        "memory": memory,
        "layer_time_ms_per_batch": layers,
        "amdahl": {
            "forward_ms_per_batch": forward,
            "conv_fraction": conv,
            "conv_fc_fraction": conv_fc,
            # Amdahl limit: the remaining time if that part became infinitely fast.
            "conv_speedup_limit": 1 / (1 - conv),
            "conv_fc_speedup_limit": 1 / (1 - conv_fc),
        },
        "kernels": kernels,
    }


def describe_environment(nvml, handle, device):
    properties = torch.cuda.get_device_properties(device)
    git = partial(subprocess.run, cwd=ROOT, capture_output=True, text=True)
    return {
        "gpu": {
            "name": nvml.nvmlDeviceGetName(handle),
            "uuid": str(properties.uuid),
            "compute_capability": f"{properties.major}.{properties.minor}",
            "multiprocessors": properties.multi_processor_count,
            "memory_mib": properties.total_memory // 2**20,
            "driver": nvml.nvmlSystemGetDriverVersion(),
            "power_limit_w": nvml.nvmlDeviceGetEnforcedPowerLimit(handle) / 1000,
            "max_sm_clock_mhz": nvml.nvmlDeviceGetMaxClockInfo(handle, nvml.NVML_CLOCK_SM),
            "max_memory_clock_mhz": nvml.nvmlDeviceGetMaxClockInfo(handle, nvml.NVML_CLOCK_MEM),
        },
        "cuda_runtime": torch.version.cuda,
        "cudnn": torch.backends.cudnn.version(),
        "versions": {"python": platform.python_version(), **{name: importlib.metadata.version(name) for name in PACKAGES}},
        "platform": platform.platform(),
        "git_commit": git(["git", "rev-parse", "HEAD"]).stdout.strip(),
        "git_dirty": bool(git(["git", "status", "--porcelain"]).stdout.strip()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", type=Path, default=ROOT / "configs" / "gpu_benchmark.yaml")
    parser.add_argument("--output", type=Path, required=True, help="New directory for results.json and plots.")
    parser.add_argument("--power", choices=POWER_METHODS, default="nvml", help="Board power telemetry source.")
    args = parser.parse_args()
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("Choose a new output directory to preserve previous results.")
    if not torch.cuda.is_available():
        parser.error("CUDA is unavailable; install the GPU environment (--extra gpu).")
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))

    device = torch.device(config["device"])
    torch.cuda.set_device(device)
    torch.backends.cudnn.allow_tf32 = torch.backends.cuda.matmul.allow_tf32 = config["allow_tf32"]
    torch.backends.cudnn.benchmark = config["cudnn_benchmark"]
    nvml.nvmlInit()
    handle = nvml.nvmlDeviceGetHandleByUUID(f"GPU-{torch.cuda.get_device_properties(device).uuid}")
    measure = partial(POWER_METHODS[args.power], nvml, handle, device, config["power_sample_interval_ms"])
    results = {
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "command": sys.argv,
        "config": config,
        "environment": describe_environment(nvml, handle, device),
        "conventions": CONVENTIONS,
        "runs": [],
    }
    args.output.mkdir(parents=True, exist_ok=True)
    output = args.output / "results.json"
    # Create the CUDA context first, then let clocks fall back to idle, so the
    # idle window measures neither context creation nor its boosted clocks.
    torch.zeros(1, device=device)
    torch.cuda.synchronize(device)
    time.sleep(config["idle_settle_seconds"])
    with measure() as idle:
        time.sleep(config["idle_power_seconds"])
    results["idle_power"] = {key: value for key, value in idle.items() if key != "trace"}
    models = {name: (ROOT / relative, *load_model(ROOT / relative, device)) for name, relative in config["checkpoints"].items()}
    # All checkpoints share the CIFAR-10 test split; take its preprocessing from the first.
    checkpoint = next(iter(models.values()))[2]
    dataset = build_cifar10_datasets(ROOT / config["data_root"], config=checkpoint["data_config"], seed=checkpoint["training_config"]["seed"])["test"]
    images = torch.stack([image for image, _ in tqdm(dataset, desc="loading test set")]).to(device)
    labels = torch.tensor(dataset.targets)
    progress = tqdm(total=len(models) * len(config["batch_sizes"]), unit="setting")
    for name, (path, model, checkpoint) in models.items():
        sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        for batch_size in config["batch_sizes"]:
            progress.set_description(f"{name} batch {batch_size}")
            run = benchmark_run(model, images, labels, batch_size, config, measure)
            run = {"model": name, "model_class": checkpoint["model_class"], "checkpoint": str(path), "checkpoint_sha256": sha256, **run}
            results["runs"].append(run)
            # Written after every setting so an interrupted session keeps its results.
            output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
            progress.write(
                f"{name} batch {batch_size}: accuracy {run['accuracy']:.4f}, {run['latency_ms_per_image']['median']:.4f} ms/image, "
                f"{run['throughput_fps']['mean']:.0f} FPS, {run['power']['mean_w']:.1f} W"
            )
            progress.update()
    progress.close()
    nvml.nvmlShutdown()
    for path in plot_results(results, args.output / "plots"):
        print(path)


if __name__ == "__main__":
    main()
