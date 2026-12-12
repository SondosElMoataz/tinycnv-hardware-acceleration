"""Plot a saved results.json: python -m gpu.plot results.json"""

import argparse
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import FuncFormatter

CONV_LAYERS = ("conv1", "conv2", "conv3")
FC_LAYERS = ("fc1", "fc2")

TEXT = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"
MODEL_COLORS = {"fp32": "#257de0", "w4a4": "#f47230"}
BATCH_COLORS = ("#257de0", "#f47230", "#00b894", "#6a4ce2")
# Conv layers in a blue ramp, FC layers in an orange ramp, the rest neutral.
LAYER_SEGMENTS = {
    "conv1": ("conv1", "#a8cdf5"),
    "conv2": ("conv2", "#5ea3ec"),
    "conv3": ("conv3", "#1f6cc4"),
    "fc1": ("fc1", "#f8a679"),
    "fc2": ("fc2", "#d9581a"),
    "other": ("BN, ReLU, pool, quantizers", "#b3b3b3"),
    "unattributed": ("gaps between layers", "#e8e8e8"),
}
STYLE = {
    "font.size": 9,
    "axes.titlesize": 10,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.edgecolor": "#cccccc",
    "axes.labelcolor": TEXT,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "axes.axisbelow": True,
    "grid.color": GRID,
    "grid.linewidth": 0.8,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "text.color": TEXT,
    "legend.frameon": False,
    "figure.facecolor": "white",
}


def compact(value):
    """Format a positive number with three significant digits and a k/M suffix."""
    for scale, suffix in ((1e6, "M"), (1e3, "k")):
        if value >= scale:
            return f"{value / scale:.3g}{suffix}"
    return f"{value:.3g}"


def run_label(run):
    return f"{run['model']} · batch {run['batch_size']}"


def bar_groups(axis, runs, metric, unit):
    """Grouped bars: one group per model, one bar per batch size, on a log axis."""
    models = list(dict.fromkeys(run["model"] for run in runs))
    batches = list(dict.fromkeys(run["batch_size"] for run in runs))
    width = 0.8 / len(batches)
    for index, batch in enumerate(batches):
        positions, values = [], []
        for group, model in enumerate(models):
            match = [run for run in runs if run["model"] == model and run["batch_size"] == batch]
            if match:
                positions.append(group + (index - (len(batches) - 1) / 2) * width)
                values.append(metric(match[0]))
        bars = axis.bar(positions, values, width * 0.92, color=BATCH_COLORS[index % len(BATCH_COLORS)], label=f"batch {batch}")
        axis.bar_label(bars, labels=[f"{compact(value)}{unit}" for value in values], padding=2, fontsize=8, color=TEXT)
    axis.set_yscale("log")
    axis.set_xticks(range(len(models)), models)
    axis.tick_params(axis="x", length=0, labelsize=9, labelcolor=TEXT)
    axis.grid(False, axis="x")
    axis.yaxis.set_major_formatter(FuncFormatter(lambda value, _: compact(value)))
    # Headroom for labels on a log axis is multiplicative.
    low, high = axis.get_ylim()
    axis.set_ylim(low, high * 3)


def plot_latency_throughput(results, runs, gpu):
    figure, axes = plt.subplots(1, 2, figsize=(10, 4.2), layout="constrained")
    bar_groups(axes[0], runs, lambda run: run["latency_ms_per_image"]["median"], " ms")
    axes[0].set(title="Latency per image (median)", ylabel="ms per image (log scale)")
    bar_groups(axes[1], runs, lambda run: run["throughput_fps"]["mean"], "")
    axes[1].set(title="Throughput (mean of full passes)", ylabel="images/s (log scale)")
    axes[1].legend(loc="upper left", ncols=2)
    figure.suptitle(f"TinyCNV inference on {gpu}: lower latency and higher throughput are better", x=0.01, ha="left", fontsize=11)
    return figure


def plot_power_traces(results, runs, gpu, idle_w):
    columns = 2 if len(runs) > 1 else 1
    rows = math.ceil(len(runs) / columns)
    figure, axes = plt.subplots(rows, columns, figsize=(10, 2.6 * rows + 0.8), sharey=True, layout="constrained", squeeze=False)
    for axis, run in zip(axes.flat, runs, strict=False):
        seconds, watts = np.asarray(run["power"]["trace"]).T
        color = MODEL_COLORS.get(run["model"], BATCH_COLORS[2])
        axis.plot(seconds, watts, color=color, linewidth=1.2)
        axis.margins(y=0.12)
        mean_w = run["power"].get("mean_w", watts.mean())
        axis.axhline(mean_w, color=TEXT, linewidth=1, linestyle="--", label="window mean")
        if idle_w is not None:
            axis.axhline(idle_w, color=MUTED, linewidth=1, linestyle=":", label=f"idle before runs ({idle_w:.1f} W)")
        axis.set_title(f"{run_label(run)}: mean {mean_w:.1f} W  ({seconds[-1]:.0f} s, {len(watts)} samples)")
        axis.set_xlim(0, seconds[-1])
        axis.set_xlabel("Time in measured window (s)")
    for axis in axes[:, 0]:
        axis.set_ylabel("Board power (W)")
    for axis in axes.flat[len(runs):]:
        axis.set_visible(False)
    low = min(np.min(np.asarray(run["power"]["trace"])[:, 1]) for run in runs)
    axes[0, 0].set_ylim(bottom=min(low, idle_w if idle_w is not None else low) * 0.85)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="outside lower center", ncols=2)
    method = runs[0]["power"].get("method", "telemetry")
    figure.suptitle(f"Board power during timed passes on {gpu} ({method}); each panel has its own time axis", x=0.01, ha="left", fontsize=11)
    return figure


def plot_mean_power(results, runs, gpu, idle_w):
    labels = [run_label(run) for run in runs]
    values = [run["power"]["mean_w"] for run in runs]
    colors = [MODEL_COLORS.get(run["model"], BATCH_COLORS[2]) for run in runs]
    figure, axis = plt.subplots(figsize=(8, 0.55 * len(runs) + 1.6), layout="constrained")
    bars = axis.barh(labels, values, height=0.6, color=colors)
    axis.bar_label(bars, labels=[f"{value:.1f} W" for value in values], padding=3, fontsize=8)
    axis.invert_yaxis()
    axis.grid(False, axis="y")
    axis.tick_params(axis="y", length=0, labelcolor=TEXT)
    if idle_w is not None:
        axis.axvline(idle_w, color=TEXT, linewidth=1, linestyle=":", label=f"idle before runs ({idle_w:.1f} W)")
        figure.legend(loc="outside lower center")
    axis.set_xlim(0, max(values + [idle_w or 0]) * 1.15)
    axis.set_xlabel("Mean board power over the measured window (W)")
    axis.set_title(f"Mean board power on {gpu} (energy over window; no per-sample trace)")
    return figure


def plot_layer_breakdown(runs):
    labels = [run_label(run) for run in runs]
    figure, axis = plt.subplots(figsize=(10, 0.6 * len(runs) + 2.0), layout="constrained")
    left = np.zeros(len(runs))
    totals = np.array([sum(run["layer_time_ms_per_batch"].values()) for run in runs])
    for key, (name, color) in LAYER_SEGMENTS.items():
        if key == "other":
            named = {*CONV_LAYERS, *FC_LAYERS, "unattributed"}
            times = np.array([sum(v for k, v in run["layer_time_ms_per_batch"].items() if k not in named) for run in runs])
        else:
            times = np.array([run["layer_time_ms_per_batch"].get(key, 0.0) for run in runs])
        shares = times / totals * 100
        bars = axis.barh(labels, shares, left=left, height=0.65, color=color, edgecolor="white", linewidth=1, label=name)
        dark = key in ("conv3", "fc2")
        axis.bar_label(bars, labels=[f"{share:.0f}%" if share >= 4 else "" for share in shares], label_type="center", fontsize=8, color="white" if dark else TEXT)
        left += shares
    for row, total in enumerate(totals):
        axis.annotate(f"{total:.2f} ms", (100, row), xytext=(4, 0), textcoords="offset points", va="center", fontsize=8, color=MUTED)
    axis.invert_yaxis()
    axis.set_xlim(0, 100)
    axis.grid(False, axis="y")
    axis.tick_params(axis="y", length=0, labelcolor=TEXT)
    axis.set_xlabel("Share of hook-instrumented forward time per batch (%); right: total ms per batch")
    axis.set_title("Forward time by layer (per-module CUDA events; hooks add launch overhead)")
    figure.legend(loc="outside lower center", ncols=len(LAYER_SEGMENTS), fontsize=8, handlelength=1.2, columnspacing=1.2)
    return figure


def plot_results(results, output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    gpu = results["environment"]["gpu"]["name"]
    runs = results["runs"]
    idle_w = results.get("idle_power", {}).get("mean_w")
    paths = []

    def save(figure, filename):
        figure.savefig(output_dir / filename, dpi=160)
        plt.close(figure)
        paths.append(output_dir / filename)

    with plt.rc_context(STYLE):
        save(plot_latency_throughput(results, runs, gpu), "latency_throughput.png")
        # A method without a power trace is shown as mean power per batch size.
        if all(run["power"].get("trace") for run in runs):
            save(plot_power_traces(results, runs, gpu, idle_w), "power_trace.png")
        else:
            save(plot_mean_power(results, runs, gpu, idle_w), "mean_power.png")
        save(plot_layer_breakdown(runs), "layer_breakdown.png")
    return paths


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    path = parser.parse_args().results
    for output in plot_results(json.loads(path.read_text(encoding="utf-8")), path.parent / "plots"):
        print(output)
