# AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "just make it output csv file rows are all searching vs utilization, latency, energy, ..."
"""Run every combination of the axes in an experiment config; write one CSV row per search.

    uv run --locked --extra cpu python experiments/run_timeloop_expr.py <config.yaml> [axis=value ...]

Finished searches are skipped, so an interrupted run can be restarted. Optional passes run in order:
each sets the mapper's search-size, and "best_per" limits it to the lowest-EDP point of the previous
pass in every group of those axes.
"""

import itertools
import math
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd
import yaml
from tqdm import tqdm


def parse_stats(path):
    """Read every "key : value" line into {component: {key: value, data space: {key: value}}}."""
    components, component, section = {}, {}, {}
    for line in map(str.strip, path.read_text().splitlines()):
        key, colon, value = (part.strip() for part in line.partition(":"))
        if line.startswith("=== ") or line == "Summary Stats" or (" <==> " in line and " = " not in line):
            component = section = components.setdefault(line.strip("= "), {})  # some are printed twice
        elif colon and value:
            section[key] = value.split()[0]
        elif colon and not line.endswith(" :"):  # "Weights:" opens a section, "key :" is an empty value
            section = component.setdefault(key, {})
    return components


def merge(files):
    """Merge the input files. Timeloop only concatenates them, which would repeat the constraint keys."""
    merged = {}
    for file in files:
        for key, value in yaml.safe_load(Path(file).read_text()).items():
            if key in merged:
                merged[key]["targets"] += value["targets"]
            else:
                merged[key] = value
    return merged


def blocks(depth, width, shapes):
    return min(math.ceil(depth / d) * math.ceil(width / w) for d, w in shapes)


def resources(node, copies=1):
    """Estimate primitives per level: SRAM -> BRAM36, regfile -> LUTRAM, one DSP per MAC, plus thresholds."""
    used = {"bram36": 0, "lutram": 0, "dsp": 0, "threshold_lut": 0}
    array = re.search(r"\[0\.\.(\d+)\]", node["name"])
    copies *= int(array.group(1)) + 1 if array else 1
    for level in node.get("local", []):
        a = level["attributes"]
        if level["class"] == "SRAM":
            used["bram36"] += copies * blocks(a["depth"], a["width"], fpga["bram36_shapes"])
            if a["word-bits"] == thresholds["bits"]:  # each partial sum read per cycle has its own comparators
                lanes = a["width"] // a["word-bits"]
                used["bram36"] += blocks(thresholds["channels"], thresholds["count"] * thresholds["bits"],
                                         fpga["bram36_shapes"])
                used["threshold_lut"] += lanes * (thresholds["count"] * thresholds["comparator_lut"]
                                                  + thresholds["count_lut"])
        elif level["class"] == "regfile":
            used["lutram"] += copies * 8 * blocks(a["depth"], a["width"], fpga["slicem_shapes"])
        elif level["class"] == "intmac":
            used["dsp"] += copies
    for child in node.get("subtree", []):
        for key, value in resources(child, copies).items():
            used[key] += value
    return used


def measure(path, spec, point):
    stats = parse_stats(path)
    size = spec["problem"]["instance"]
    outputs = size["M"] * size["P"] * size["Q"]
    # Timeloop's inputs include the zero padding; only the image itself is stored.
    stored_inputs = size["P"] * size["Q"] / ((size["P"] + size["R"] - 1) * (size["Q"] + size["S"] - 1))
    stored_outputs = 1 / 4 if set(point.values()) & set(cfg.get("pooled", [])) else 1  # 2x2 max-pooling
    summary, mac = stats.pop("Summary Stats"), stats.pop("MAC")
    energy = {"MAC": float(mac["Energy (total)"]), "Network": 0}
    for name, component in stats.items():
        spaces = {key: float(value["Energy (total)"]) for key, value in component.items()
                  if isinstance(value, dict) and "Energy (total)" in value}
        if " <==> " not in name:
            if component["Instances"] == "1":  # shared memory, not a register file inside the PEs
                if component["Word bits"] == mac["Word bits"]:  # GLB and DDR, after thresholds and pooling
                    spaces["Inputs"] *= stored_inputs
                    spaces["Outputs"] *= stored_outputs
                elif not set(point.values()) & set(cfg.get("no_thresholds", [])):  # partial sums, one channel per row
                    energy["Thresholds"] = outputs * (thresholds["count"] * thresholds["compare_energy"]
                                                      + thresholds["read_energy"] / int(component["Block size"]))
            energy[name] = sum(spaces.values())
            continue
        # Timeloop charges every word as a MAC operand (4 bit); partial sums are wider (18 bit).
        if spaces.get("Outputs"):
            spaces["Outputs"] *= int(component["Word bits"]) / int(mac["Word bits"])
        energy["Network"] += sum(spaces.values())
    total, cycles = sum(energy.values()), int(summary["Cycles"])
    off_chip = sum(energy[level["name"]] for level in spec["architecture"]["subtree"][0]["local"]
                   if level["class"] == "DRAM")
    return {"macs": int(mac["Computes (total)"]), "utilization": float(summary["Utilization"]), "cycles": cycles,
            "latency_ms": round(cycles / cfg["clock_mhz"] / 1000, 5),
            "energy": round(total, 1), "energy_on_chip": round(total - off_chip, 1), "edp": round(total * cycles, 1),
            **{f"energy_{name}": round(value, 1) for name, value in energy.items()}}


if __name__ == "__main__":
    cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
    only = dict(arg.split("=") for arg in sys.argv[2:])
    fpga = yaml.safe_load(Path(cfg["fpga"]).read_text())
    thresholds = yaml.safe_load(Path(cfg["thresholds"]).read_text())
    out = Path(cfg["output"])

    points = [dict(zip(cfg["axes"], names)) for names in itertools.product(*cfg["axes"].values())]
    points = [p for p in points if all(str(p[axis]) == value for axis, value in only.items())]
    rows = []
    for name, settings in cfg.get("passes", {"": {}}).items():
        if "best_per" in settings:
            previous = pd.DataFrame(rows[-len(points):]).dropna(subset=["edp"])
            best = previous.sort_values("edp").drop_duplicates(settings["best_per"])
            points = best[list(cfg["axes"])].to_dict("records")
        runs = [(out / name / "/".join(map(str, p.values())) / "timeloop-mapper.stats.txt", p) for p in points]
        # Finished searches go first, so that the time estimate covers only the remaining ones.
        runs.sort(key=lambda run: not run[0].exists())
        done = sum(stats.exists() for stats, _ in runs)
        with tqdm(total=len(runs), initial=done, desc=name or "search", unit="search") as bar:
            for i, (stats, point) in enumerate(runs):
                spec = merge(cfg["common"] + [f for axis, value in point.items() for f in cfg["axes"][axis][value]])
                if i >= done:
                    bar.set_postfix_str(" ".join(map(str, point.values())))
                    spec["mapper"]["search-size"] = settings.get("search-size", spec["mapper"]["search-size"])
                    stats.parent.mkdir(parents=True, exist_ok=True)
                    (stats.parent / "input.yaml").write_text(yaml.safe_dump(spec, sort_keys=False))
                    with open(stats.parent / "timeloop-mapper.log", "w") as log:
                        subprocess.run(["timeloop-mapper", "input.yaml"], cwd=stats.parent, stdout=log, stderr=log,
                                       check=False)
                    bar.update()
                rows.append({"pass": name} | point | resources(spec["architecture"]["subtree"][0])
                            | (measure(stats, spec, point) if stats.exists() else {}))
                # Empty cells: no valid mapping found.
                pd.DataFrame(rows).convert_dtypes().to_csv(out / "results.csv", index=False)
