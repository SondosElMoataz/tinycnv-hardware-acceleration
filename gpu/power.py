"""Summary of timestamped NVIDIA power samples."""

import statistics
from itertools import pairwise


def summarize_samples(rows, seconds, method):
    """Trapezoid-integrate irregular samples, holding the endpoint watts to each window edge."""
    times, watts, utilization, clocks, memory, temperature = zip(*rows, strict=True)
    trace = list(zip(times, watts, strict=True))
    samples = [(0, watts[0]), *trace, (seconds, watts[-1])]
    energy = sum((t1 - t0) * (w0 + w1) / 2 for (t0, w0), (t1, w1) in pairwise(samples))
    return {
        "method": method,
        "energy_j": energy,
        "mean_w": energy / seconds,
        "window_seconds": seconds,
        "samples": len(trace),
        "sample_mean_w": statistics.fmean(watts),
        "sample_max_w": max(watts),
        "gpu_utilization_percent_mean": statistics.fmean(utilization),
        "sm_clock_mhz_mean": statistics.fmean(clocks),
        "memory_used_mib_max": max(memory),
        # Board power rises with temperature at a fixed clock, so runs at different temperatures are not directly comparable.
        "temperature_c_mean": statistics.fmean(temperature),
        "temperature_c_max": max(temperature),
        "trace": trace,
    }
