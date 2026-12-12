"""Custom RTL column of the comparison matrix from simulation and Vivado reports.

    python -m rtl.benchmark --sim-log build/rtl/sim_gating1.log \
        --vivado build/vivado/gating1 --output results/rtl/gating1

Inputs:
- the tb_tinycnv_top log, whose PASS lines give cycles and issued MACs per
  bit-accurately verified image;
- the directory written by rtl/vivado/implement.tcl: timing.txt,
  utilization.rpt and power.rpt (with a SAIF file from real CIFAR-10 inputs).

Latency is measured cycles x the implemented clock period, valid only when the
worst negative slack is >= 0. Energy is Vivado chip power x latency.
"""

import argparse
import json
import re
import statistics
import sys
from datetime import UTC, datetime
from pathlib import Path

PASS_LINE = re.compile(r"PASS image=(\d+) gating=(\d) cycles=(\d+) issued=(\d+) updates=(\d+)")
UTILIZATION_ROWS = {"luts": "CLB LUTs", "ffs": "CLB Registers", "bram_tiles": "Block RAM Tile", "dsps": "DSPs"}
POWER_ROWS = {
    "total_w": "Total On-Chip Power (W)",
    "dynamic_w": "Dynamic (W)",
    "static_w": "Device Static (W)",
    "confidence": "Confidence Level",
    "design_nets_matched": "Design Nets Matched",
}
CONVENTIONS = {
    "latency": "cycles from start to done of one image (weights and pixels preloaded) x implemented clock period",
    "throughput": "1000 / latency (ms); the design processes one image at a time, so batch size does not change it",
    "power": "Vivado post-route on-chip power (chip level, not board level) with SAIF activity",
    "energy_per_inference": "total on-chip power x latency",
    "ops": "2 x issued MACs per image, counted in simulation",
}


def table_rows(text):
    """Cells of every `| a | b | ... |` row in a Vivado text report."""
    for line in text.splitlines():
        if line.startswith("|") and line.rstrip().endswith("|"):
            yield [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_sim_log(text):
    images = [dict(zip(("image", "gating", "cycles", "issued", "updates"), map(int, match.groups()), strict=True)) for match in PASS_LINE.finditer(text)]
    if not images:
        raise ValueError("No PASS lines in the simulation log")
    return images


def parse_timing(text):
    values = dict(line.split(maxsplit=1) for line in text.splitlines() if line.strip())
    return {**values, "period_ns": float(values["period_ns"]), "wns_ns": float(values["wns_ns"]), "zero_gating": int(values["zero_gating"])}


def parse_utilization(text):
    """Used, available and percent of the main resources, from the first table listing each."""
    result, header = {}, None
    for cells in table_rows(text):
        if "Site Type" in cells and "Used" in cells and "Util%" in cells:
            header = cells
            continue
        if header is None or len(cells) != len(header):
            continue
        row = dict(zip(header, cells, strict=True))
        for key, name in UTILIZATION_ROWS.items():
            if row["Site Type"] == name and key not in result:
                result[key] = {"used": float(row["Used"]), "available": float(row["Available"]), "percent": float(row["Util%"])}
    missing = set(UTILIZATION_ROWS) - set(result)
    if missing:
        raise ValueError(f"Utilization report lacks {sorted(missing)}")
    return result


def parse_power(text):
    result = {}
    for cells in table_rows(text):
        for key, name in POWER_ROWS.items():
            if len(cells) >= 2 and cells[0] == name and key not in result:
                result[key] = float(cells[1]) if key.endswith("_w") else cells[1]
    for key in ("total_w", "dynamic_w", "static_w"):
        if key not in result:
            raise ValueError(f"Power report lacks {POWER_ROWS[key]!r}")
    return result


def evaluate(images, timing, utilization, power):
    if timing["wns_ns"] < 0:
        raise ValueError(f"WNS {timing['wns_ns']} ns < 0: timing is not met at {timing['period_ns']} ns")
    if {image["gating"] for image in images} != {timing["zero_gating"]}:
        raise ValueError("The simulation log and the implementation use different ZERO_GATING settings")
    cycles = [image["cycles"] for image in images]
    issued = {image["issued"] for image in images}
    if len(issued) != 1:
        raise ValueError(f"Issued MACs differ between images: {sorted(issued)}")
    ops = 2 * issued.pop()
    latency_ms = statistics.fmean(cycles) * timing["period_ns"] * 1e-6
    energy_mj = power["total_w"] * latency_ms
    return {
        "images_verified": len(images),
        "cycles_per_image": {"mean": statistics.fmean(cycles), "min": min(cycles), "max": max(cycles)},
        "mac_updates_per_image_mean": statistics.fmean(image["updates"] for image in images),
        "clock_mhz": 1000 / timing["period_ns"],
        # Informative only: the clock the routed design could reach; latency uses the implemented period.
        "fmax_estimate_mhz": 1000 / (timing["period_ns"] - timing["wns_ns"]),
        "latency_ms_per_image": latency_ms,
        "throughput_fps": 1000 / latency_ms,
        "power": power,
        "energy_mj_per_image": energy_mj,
        "dynamic_energy_mj_per_image": power["dynamic_w"] * latency_ms,
        "ops_per_image": ops,
        "gops_per_watt": ops / (energy_mj * 1e-3) / 1e9,
        "utilization": utilization,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sim-log", type=Path, required=True, help="tb_tinycnv_top output with PASS lines.")
    parser.add_argument("--vivado", type=Path, required=True, help="Output directory of rtl/vivado/implement.tcl.")
    parser.add_argument("--output", type=Path, required=True, help="New directory for results.json.")
    args = parser.parse_args()
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("Choose a new output directory to preserve previous results.")
    timing = parse_timing((args.vivado / "timing.txt").read_text(encoding="utf-8"))
    power = parse_power((args.vivado / "power.rpt").read_text(encoding="utf-8"))
    if timing.get("saif", "none") == "none":
        print("warning: no SAIF was read; power uses vectorless activity", file=sys.stderr)
    metrics = evaluate(
        parse_sim_log(args.sim_log.read_text(encoding="utf-8")),
        timing,
        parse_utilization((args.vivado / "utilization.rpt").read_text(encoding="utf-8")),
        power,
    )
    results = {
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "command": sys.argv,
        "inputs": {"sim_log": str(args.sim_log), "vivado": str(args.vivado)},
        "implementation": timing,
        "conventions": CONVENTIONS,
        **metrics,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    use = metrics["utilization"]
    print(
        f"clock {metrics['clock_mhz']:.1f} MHz (WNS {timing['wns_ns']:.3f} ns), "
        f"latency {metrics['latency_ms_per_image']:.4f} ms, {metrics['throughput_fps']:.1f} FPS, "
        f"power {power['total_w']:.3f} W, {metrics['energy_mj_per_image']:.4f} mJ/image, {metrics['gops_per_watt']:.2f} GOPS/W, "
        f"LUT {use['luts']['percent']}% FF {use['ffs']['percent']}% BRAM {use['bram_tiles']['percent']}% DSP {use['dsps']['percent']}%"
    )


if __name__ == "__main__":
    main()
