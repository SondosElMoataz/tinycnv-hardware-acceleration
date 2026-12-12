"""Plot a saved results.json: python -m gpu.plot results.json"""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

CONV_LAYERS = ("conv1", "conv2", "conv3")
FC_LAYERS = ("fc1", "fc2")


@plt.style.context(["seaborn-v0_8-whitegrid", "seaborn-v0_8-deep"])
def plot_results(results, output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    gpu = results["environment"]["gpu"]["name"]
    runs = results["runs"]
    labels = [f"{run['model']} · batch {run['batch_size']}" for run in runs]
    paths = []

    def save(figure, filename):
        figure.savefig(output_dir / filename, dpi=160)
        plt.close(figure)
        paths.append(output_dir / filename)

    metrics = pd.json_normalize(runs).set_index(["model", "batch_size"])
    figure, axes = plt.subplots(1, 2, figsize=(10, 4), layout="constrained")
    for axis, column, title in (
        (axes[0], "latency_ms_per_image.median", "Median latency per image (ms)"),
        (axes[1], "throughput_fps.mean", "Throughput (images/s)"),
    ):
        metrics[column].unstack("batch_size", sort=False).add_prefix("Batch ").plot.bar(ax=axis, rot=0, logy=True, legend=False)
        axis.set(title=title, xlabel="")
        axis.grid(False, axis="x")
        axis.margins(y=0.15)
        for bars in axis.containers:
            axis.bar_label(bars, fmt="%.3g", padding=2, fontsize=8)
    axes[0].legend()
    figure.suptitle(f"TinyCNV inference on {gpu}")
    save(figure, "latency_throughput.png")

    # Zeus records no power trace, only window energy.
    figure, axis = plt.subplots(figsize=(8, 3.6), layout="constrained")
    if all(run["power"].get("trace") for run in runs):
        for run, label in zip(runs, labels, strict=True):
            seconds, watts = zip(*run["power"]["trace"], strict=True)
            axis.plot(seconds, watts, label=label)
        axis.set(xlabel="Time in measured window (s)", ylabel="Board power (W)")
        axis.legend()
        filename = "power_trace.png"
    else:
        axis.barh(labels, [run["power"]["mean_w"] for run in runs])
        axis.set_xlabel("Mean board power (W)")
        filename = "mean_power.png"
    axis.set_title(f"Board power on {gpu}")
    save(figure, filename)

    times = pd.DataFrame([run["layer_time_ms_per_batch"] for run in runs], index=labels)
    layers = times.reindex(columns=[*CONV_LAYERS, *FC_LAYERS], fill_value=0).fillna(0)
    layers["other"] = times.sum(axis=1) - layers.sum(axis=1)
    shares = layers.div(times.sum(axis=1), axis=0) * 100
    figure, axis = plt.subplots(figsize=(9, 0.6 * len(runs) + 2), layout="constrained")
    shares.plot.barh(ax=axis, stacked=True, width=0.8)
    for bars in axis.containers:
        axis.bar_label(bars, label_type="center", fontsize=8, labels=[f"{v:.0f}%" if v >= 6 else "" for v in bars.datavalues])
    axis.invert_yaxis()
    axis.grid(False)
    axis.set(title="Forward time by layer (other includes BN, ReLU, pooling, quantizers and gaps)", xlabel="Share of forward time (%)", xlim=(0, 100))
    axis.legend(ncols=len(shares.columns), loc="upper center", bbox_to_anchor=(0.5, -0.25))
    save(figure, "layer_breakdown.png")
    return paths


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    path = parser.parse_args().results
    for output in plot_results(json.loads(path.read_text(encoding="utf-8")), path.parent / "plots"):
        print(output)
