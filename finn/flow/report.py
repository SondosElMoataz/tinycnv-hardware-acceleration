"""Collect the results of one FINN build, labelled by kind of evidence. Standard library only.

    python3 finn/flow/report.py --build build/finn/<name> --output results/finn/<name>
    python3 finn/flow/report.py --build build/finn/<name> --window    # SAIF window as shell variables

Evidence kinds:
    analytical_estimate   FINN's formulas; no simulation or synthesis
    simulation            measured in RTL simulation of the stitched design
    post_implementation   reports of the routed design
    derived               arithmetic on simulation and post-implementation values only
"""

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OPS = 2 * 2_867_840  # multiply and add of every MAC in one image, padding included (as for the RTL)
UTILIZATION = {"luts": "CLB LUTs", "ffs": "CLB Registers", "bram_tiles": "Block RAM Tile", "dsps": "DSPs"}
POWER = {
    "total_w": "Total On-Chip Power (W)",
    "dynamic_w": "Dynamic (W)",
    "static_w": "Device Static (W)",
    "confidence": "Confidence Level",
    "design_nets_matched": "Design Nets Matched",
}


def table_rows(text):
    for line in text.splitlines():
        if line.startswith("|") and line.rstrip().endswith("|"):
            yield [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_utilization(text):
    result, header = {}, None
    for cells in table_rows(text):
        if "Site Type" in cells and "Used" in cells:
            header = cells
        elif header and len(cells) == len(header):
            row = dict(zip(header, cells))
            for key, name in UTILIZATION.items():
                if row["Site Type"].rstrip("*") == name and key not in result:
                    result[key] = {"used": float(row["Used"]), "available": float(row["Available"]), "percent": float(row["Util%"])}
    missing = set(UTILIZATION) - set(result)
    if missing:
        raise ValueError(f"Utilization report lacks {sorted(missing)}")
    return result


def parse_power(text):
    result = {}
    for cells in table_rows(text):
        for key, name in POWER.items():
            if len(cells) >= 2 and cells[0] == name and key not in result:
                result[key] = float(cells[1]) if key.endswith("_w") else cells[1]
    missing = set(POWER) - set(result)
    if missing:
        raise ValueError(f"Power report lacks {sorted(missing)}; was a SAIF file read?")
    return result


def parse_timing(text):
    values = dict(line.split(maxsplit=1) for line in text.splitlines() if line.strip())
    return {key: float(value) if key.endswith("_ns") else value for key, value in values.items()}


def read_json(path):
    return json.loads(path.read_text()) if path.is_file() else None


def simulated_performance(hardware):
    raw = read_json(hardware / "report/rtlsim_performance.json")
    if raw is None:
        return None
    if not raw.get("interval_is_steady_state"):
        raise ValueError("The RTL simulation has no steady-state interval; simulate more frames")
    return {"latency_cycles": int(raw["latency_cycles"]), "interval_cycles": int(raw["interval_cycles"])}


def verification(hardware):
    counts = {}
    for path in (hardware / "verification_output").glob("verify_*"):
        match = re.match(r"verify_(.+)_\d+_(SUCCESS|FAIL)\.", path.name)
        if match:
            entry = counts.setdefault(match[1], {"passed": 0, "failed": 0})
            entry["passed" if match[2] == "SUCCESS" else "failed"] += 1
    return counts


def netlist_frames(sim):
    log = sim / "netsim.txt"
    if not log.is_file():
        return None
    text = log.read_text()
    if "DONE frames=" not in text or "ERROR" in text:
        raise ValueError(f"The netlist simulation did not pass: {log}")
    return len(re.findall(r"^PASS frame=", text, re.MULTILINE))


def saif_window(performance, period_ns, images=2, verified=4):
    """Record whole images in steady state, once the first ones have been compared with the golden logits."""
    latency, interval = performance["latency_cycles"], performance["interval_cycles"]
    end = latency + (verified - 1 + images) * interval
    # One more image than fits before the end, so inputs still arrive when recording stops.
    return {"PERIOD_PS": round(period_ns * 1000), "DUMP_AFTER": verified, "DUMP_CYCLES": images * interval, "FRAMES": math.ceil(end / interval) + 1}


def derive(performance, timing, power):
    period = timing["period_ns"]
    latency_ms = performance["latency_cycles"] * period * 1e-6
    interval_ms = performance["interval_cycles"] * period * 1e-6
    result = {
        "evidence": "derived",
        "clock_mhz": 1000 / period,
        "fmax_estimate_mhz": 1000 / (period - timing["wns_ns"]),
        "latency_ms": latency_ms,
        "throughput_fps": 1000 / interval_ms,
    }
    if power:
        result.update(
            energy_mj_power_x_latency=power["total_w"] * latency_ms,
            energy_mj_per_image_streaming=power["total_w"] * interval_ms,
            gops_per_watt_single_image=OPS / (power["total_w"] * latency_ms * 1e-3) / 1e9,
            gops_per_watt_streaming=OPS / (power["total_w"] * interval_ms * 1e-3) / 1e9,
        )
    return result


def collect(build):
    hardware, impl = build / "hardware", build / "impl"
    source = hardware if (hardware / "report/estimate_network_performance.json").is_file() else build / "estimate"
    identity = read_json(source / "build.json")
    if identity is None:
        raise ValueError(f"No build found in {build}")
    results = {"config": identity["config"], "pins": identity["pins"], "fingerprint": identity["fingerprint"]}

    estimate = read_json(source / "report/estimate_network_performance.json")
    if estimate:
        resources = read_json(source / "report/estimate_layer_resources.json")["total"]
        results["analytical_estimate"] = {"evidence": "analytical_estimate", "interval_cycles": estimate["max_cycles"], "latency_cycles_upper": estimate["critical_path_cycles"], "resources": resources}

    checks = {name: read_json(source / f"report/check_{name}.json") for name in ("streamlined", "hw_graph", "final_parameters")}
    if all(checks.values()):
        accuracy = read_json(ROOT / "results/seed42-v1/integer-test.json")
        results["functional"] = {
            "graph_checks": "all weights, thresholds, golden sums, codes and logits equal the integer reference",
            "accuracy": accuracy["integer_accuracy"],
            "accuracy_basis": "10,000-image result of the integer model, whose parameters this design contains bit for bit; simulation covers only the images counted below",
        }

    performance = simulated_performance(hardware)
    if performance:
        counts = verification(hardware)
        if not counts or any(entry["failed"] for entry in counts.values()):
            raise ValueError(f"Simulation did not verify the design: {counts}")
        results["simulation"] = {"evidence": "simulation", **performance, "images_verified": counts}

    if (impl / "timing.txt").is_file():
        timing = parse_timing((impl / "timing.txt").read_text())
        if timing["wns_ns"] < 0 or timing["whs_ns"] < 0:
            raise ValueError(f"Timing is not met (WNS {timing['wns_ns']} ns, WHS {timing['whs_ns']} ns); latency must not be reported")
        release = identity["pins"]["XILINX_VERSION"]
        if not timing["vivado_version"].startswith(release):
            raise ValueError(f"Implemented with Vivado {timing['vivado_version']}, but built for {release}")
        if not performance:
            raise ValueError("Post-route results need the simulated cycle counts of the same build")
        power = parse_power((impl / "power.rpt").read_text()) if (impl / "power.rpt").is_file() else None
        results["post_implementation"] = {
            "evidence": "post_implementation",
            "timing": timing,
            "utilization": parse_utilization((impl / "utilization.rpt").read_text()),
            "power": power,
            "netlist_frames_verified": netlist_frames(build / "sim"),
        }
        results["derived"] = derive(performance, timing, power)
    return results


def copy(source, target, roots):
    """Copy a text file without host names and local paths, as in the RTL results."""
    if source.is_file():
        text = "".join(line for line in source.read_text().splitlines(keepends=True) if not re.match(r"\|\s*(Host|Command)\s*:", line))
        for root in roots:
            text = text.replace(f"{root}/", "")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)


def write_results(build, output, results):
    """The standard result directory: one subdirectory per kind of evidence, plus inputs and checksums."""
    source = build / ("hardware" if "simulation" in results else "estimate")
    if not (source / "build.json").is_file():
        source = build / "hardware"
    roots = (ROOT, build.resolve().parent)
    output.mkdir(parents=True, exist_ok=True)
    (output / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    config = ROOT / "finn/configs" / results["config"]
    for name in ("folding.json", "specialize.json"):
        copy(config / name, output / "inputs" / name, roots)
    copy(source / "build.json", output / "inputs/build.json", roots)
    for name in ("check_streamlined", "check_hw_graph", "check_final_parameters", "logit_scale"):
        copy(source / f"report/{name}.json", output / "functional" / f"{name}.json", roots)
    for name in ("estimate_network_performance", "estimate_layer_cycles", "estimate_layer_resources"):
        copy(source / f"report/{name}.json", output / "analytical_estimate" / f"{name}.json", roots)
    if "simulation" in results:
        copy(build / "hardware/report/rtlsim_performance.json", output / "simulation/rtlsim_performance.json", roots)
        copy(build / "hardware/final_hw_config.json", output / "simulation/final_hw_config.json", roots)
    if "post_implementation" in results:
        for name in ("timing.txt", "timing_summary.rpt", "utilization.rpt", "utilization_hierarchical.rpt", "route_status.rpt", "power.rpt", "weights.txt"):
            copy(build / "impl" / name, output / "post_implementation" / name, roots)
        copy(build / "sim/netsim.txt", output / "post_implementation/netsim.txt", roots)
    files = sorted(p for p in output.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    sums = (f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(output)}\n" for p in files)
    (output / "SHA256SUMS").write_text("".join(sums))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="Result directory of the configuration")
    parser.add_argument("--window", action="store_true", help="Print PERIOD_PS, DUMP_AFTER, DUMP_CYCLES and FRAMES")
    args = parser.parse_args()
    if args.window:
        performance = simulated_performance(args.build / "hardware")
        if performance is None:
            parser.error("The hardware stage has no simulated performance yet")
        period = parse_timing((args.build / "impl/timing.txt").read_text())["period_ns"]
        print("\n".join(f"{key}={value}" for key, value in saif_window(performance, period).items()))
        return
    results = collect(args.build)
    if args.output:
        write_results(args.build, args.output, results)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
