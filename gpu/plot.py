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


def device_times(entries):
    """Group saved T4 symbols by activity. Specific helpers precede generic kernels."""
    families = {
        "Convolution": ("implicit_convolve", "scudnn", "winograd"),
        "BatchNorm": ("bn_fw_inf", "batch_norm"),
        "Max pool": ("max_pool",),
        "Matrix multiply": ("gemvx", "sgemm"),
        "Clamp": ("launch_clamp",),
        "Copies": ("Memcpy", "direct_copy"),
        "Other elementwise": ("elementwise_kernel",),
    }
    times = dict.fromkeys([*families, "Other activity"], 0.0)
    for entry in entries:
        for label, symbols in families.items():
            if any(symbol in entry["name"] for symbol in symbols):
                break
        else:
            label = "Other activity"
        times[label] += entry["device_us_per_batch"]
    return times


def plot_layer_breakdown(runs):
    groups = {
        "conv": "Convolution", "bn": "BatchNorm", "pool": "Max pool", "fc": "Fully connected",
        "relu": "ReLU", "input_quant": "Input quantizer", "flatten": "Flatten", "unattributed": "Gaps",
    }
    modules = []
    for run in runs:
        times = dict.fromkeys(groups.values(), 0.0)
        for name, value in run["layer_time_ms_per_batch"].items():
            label = groups.get(name.rstrip("0123456789"), name)
            times[label] = times.get(label, 0.0) + value
        modules.append(times)

    panels = [("Forward time with module hooks", modules, "ms")]
    if all(run.get("kernels") for run in runs):
        panels.append(("Summed CUDA device time", [device_times(r["kernels"]) for r in runs], "µs"))

    width = max(5, 1.7 + 0.88 * len(runs))
    figure, axes = plt.subplots(1, len(panels), figsize=(width * len(panels), 3.9), layout="constrained", squeeze=False)
    columns = [f"{r['model'].upper()}\nBatch {r['batch_size']}" for r in runs]
    for axis, (title, data, unit) in zip(axes.flat, panels, strict=True):
        rows = list(dict.fromkeys(key for times in data for key in times))
        values = np.array([[times.get(key, 0) for times in data] for key in rows])
        totals = values.sum(axis=0)
        shares = 100 * values / totals
        axis.imshow(shares, cmap="Blues", vmin=0, vmax=60, aspect="auto")
        axis.grid(False)
        axis.set_xticks(range(len(columns)), columns)
        axis.set_yticks(range(len(rows)), rows)
        axis.tick_params(top=True, labeltop=True, bottom=False, labelbottom=False, length=0)
        axis.set_title(title, pad=10)
        for (i, j), share in np.ndenumerate(shares):
            axis.text(j, i, f"{share:.1f}%" if share else "–", ha="center", va="center",
                      color="white" if share > 32 else TEXT)
        for j, total in enumerate(totals):
            axis.text(j, len(rows), f"{total:.2f}" if unit == "ms" else f"{total:,.1f}",
                      ha="center", va="center", weight="bold")
        axis.text(-0.58, len(rows), f"{unit} / batch", ha="right", va="center", weight="bold")
    return figure


def plot_device_summary(runs):
    totals = [device_times(run["kernels"]) for run in runs]
    figure, axis = plt.subplots(figsize=(9, 3.2), layout="constrained")
    labels = [f"{run['model'].upper()}   ·   Batch {run['batch_size']}" for run in runs]
    left = np.zeros(len(runs))
    segments = [
        ("Convolution", ("Convolution",), "#165594"),
        ("FC / matrix multiply", ("Matrix multiply",), "#6951a3"),
        ("BatchNorm", ("BatchNorm",), "#087965"),
        ("ReLU / clamp", ("Clamp",), "#efc357"),
        ("Max pool", ("Max pool",), "#95d4eb"),
        ("Other elementwise", ("Other elementwise",), "#ad4219"),
        ("Copies / other", ("Copies", "Other activity"), "#d6dce5"),
    ]
    for label, families, color in segments:
        shares = np.array([100 * sum(t[key] for key in families) / sum(t.values()) for t in totals])
        bars = axis.barh(labels, shares, left=left, height=0.68, color=color, label=label)
        ink = TEXT if label in ("ReLU / clamp", "Max pool", "Copies / other") else "white"
        axis.bar_label(bars, labels=[f"{v:.1f}%" if v >= 5 else "" for v in shares],
                       label_type="center", color=ink, weight="bold", fontsize=8)
        left += shares
    axis.set_xlim(0, 100)
    axis.invert_yaxis()
    axis.set_xticks([])
    axis.tick_params(axis="y", length=0, labelcolor=TEXT, labelsize=11)
    axis.grid(False)
    axis.spines[:].set_visible(False)
    figure.legend(loc="outside upper center", ncols=4, fontsize=10, columnspacing=1.3, handlelength=1.5)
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
        if all(run.get("kernels") for run in runs):
            save(plot_device_summary(runs), "device_summary.png")
    return paths


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    path = parser.parse_args().results
    for output in plot_results(json.loads(path.read_text(encoding="utf-8")), path.parent / "plots"):
        print(output)
