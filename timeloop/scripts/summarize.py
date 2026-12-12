#!/usr/bin/env python3
"""Summarise TinyCNV Timeloop runs and test how robust the dataflow ranking is to energy coefficients.

Reads <runs>/<dataflow>/<layer>/timeloop-*.stats.txt and *.map.txt; writes summary.md and summary.csv.

Energy is in ERT units (see arch/ert.yaml). Timeloop's network energy is replaced: array-network
traffic is costed as ingresses x hops x bits x E_BIT_HOP, with 4-bit operands and 18-bit partial sums.
No spatial-reduction adder energy is added: every dataflow performs exactly one add per MAC, and the
MAC coefficient already includes that add.
"""

import argparse
import csv
import re
from pathlib import Path

E_BIT_HOP = 2 / (16 * 5.5)  # Eyeriss network cost 2 per 16-bit word over the 5.5-hop mean unicast
BITS = {"Weights": 4, "Inputs": 4, "Outputs": 18}
CLASSES = {  # energy class -> Timeloop levels
    "MAC": ["MAC"],
    "RF": ["PsumRF", "WeightRF", "InputRF"],
    "AccBuf": ["AccBuf"],
    "GLB": ["GLB"],
    "MainMemory": ["MainMemory"],
}
STORAGE = ["MainMemory", "GLB", "AccBuf", "PsumRF", "WeightRF", "InputRF"]
DATAFLOWS = ["ws", "os", "free"]
LAYERS = ["conv1", "conv2", "conv3", "fc1", "fc2"]


def num(text, label):
    match = re.search(rf"{re.escape(label)}\s*:\s*([-\d.e+]+)", text)
    return float(match.group(1)) if match else 0.0


def parse_stats(path):
    text = path.read_text()
    levels_text, networks_text = text.split("\nNetworks\n", 1)
    run = {
        "cycles": int(num(text, "\nCycles")),
        "utilization": num(text, "\nUtilization"),
        "energy": {},
        "accesses": {},
        "network": {},
    }
    for block in re.split(r"\n=== ", levels_text)[1:]:
        name = block.split(" ===", 1)[0]
        if name == "MAC":
            run["macs"] = int(num(block, "Computes (total)"))
            run["energy"]["MAC"] = num(block, "Energy (total)")
            continue
        energy = accesses = 0.0
        for ds in BITS:
            part = re.search(rf"\n    {ds}:\n(.*?)(?=\n    \w+:\n|\Z)", block, re.S)
            if not part:
                continue
            p = part.group(1)
            inst = num(p, "Utilized instances (max)")
            accesses += inst * sum(num(p, f"Scalar {k} (per-instance)") for k in ("reads", "fills", "updates"))
            energy += num(p, "Energy (total)")
        run["energy"][name] = energy
        run["accesses"][name] = int(accesses)
    for block in re.split(r"\nNetwork \d+\n-+\n", networks_text)[1:]:
        for ds in BITS:
            part = re.search(rf"\n    {ds}:\n(.*?)(?=\n    \w+:\n|\Z)", block, re.S)
            if not part:
                continue
            hops = num(part.group(1), "Average number of hops")
            if hops == 0:
                continue  # fanout-1 links: transfer cost is part of the buffer access
            ingresses = num(part.group(1), "Ingresses")
            run["network"][ds] = run["network"].get(ds, 0.0) + ingresses * hops
    run["energy"]["Network"] = sum(h * BITS[ds] * E_BIT_HOP for ds, h in run["network"].items())
    return run


def parse_map(path):
    """Return {level: 'temporal loops [spatial loops]'} in outer-to-inner order."""
    tiles, level = {}, None
    for line in path.read_text().splitlines():
        header = re.match(r"^(\w+) \[", line)
        if header:
            level = header.group(1)
            tiles[level] = ([], [])
        loop = re.search(r"for (\w+) in \[0:(\d+)\)( \(Spatial-([XY])\))?", line)
        if loop and level and int(loop.group(2)) > 1:
            dim, n, axis = loop.group(1), loop.group(2), loop.group(4)
            tiles[level][1 if axis else 0].append(f"{dim}{n}{axis or ''}")
    return {k: " ".join(t) + (f" [{' '.join(s)}]" if s else "") for k, (t, s) in tiles.items() if t or s}


def class_energy(run):
    out = {c: sum(run["energy"].get(lvl, 0.0) for lvl in lvls) for c, lvls in CLASSES.items()}
    out["Network"] = run["energy"]["Network"]
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", type=Path, help="directory containing <dataflow>/<layer>/ runs")
    parser.add_argument("--output", type=Path, help="output directory (default: runs)")
    args = parser.parse_args()
    out_dir = args.output or args.runs

    runs = {}
    for df in DATAFLOWS:
        for layer in LAYERS:
            d = args.runs / df / layer
            stats = sorted(d.glob("timeloop-*.stats.txt"))
            if stats:
                runs[(df, layer)] = parse_stats(stats[0]) | {"map": parse_map(stats[0].with_name(stats[0].name.replace("stats", "map")))}

    rows, md = [], ["# TinyCNV Timeloop results", "",
                    "Energy is in relative ERT units (1 = one 16-bit RF read), not pJ. Accesses are scalar words.", "",
                    "## Performance and energy", "",
                    "| Layer | Dataflow | MACs | Cycles | Util. | Energy/MAC | MAC | RF | AccBuf | GLB | MainMem | Network |",
                    "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for (df, layer), r in sorted(runs.items(), key=lambda kv: (LAYERS.index(kv[0][1]), DATAFLOWS.index(kv[0][0]))):
        ce = class_energy(r)
        total = sum(ce.values())
        r["total"] = total
        per = {c: v / r["macs"] for c, v in ce.items()}
        md.append(f"| {layer} | {df} | {r['macs']:,} | {r['cycles']:,} | {r['utilization']:.2f} | {total / r['macs']:.3f} | "
                  + " | ".join(f"{per[c]:.3f}" for c in ["MAC", "RF", "AccBuf", "GLB", "MainMemory", "Network"]) + " |")
        rows.append({"layer": layer, "dataflow": df, "macs": r["macs"], "cycles": r["cycles"],
                     "utilization": r["utilization"], "energy_total": round(total, 1),
                     **{f"energy_{c}": round(v, 1) for c, v in ce.items()},
                     **{f"accesses_{s}": r["accesses"].get(s, 0) for s in STORAGE},
                     **{f"array_hops_{ds}": round(h, 1) for ds, h in r["network"].items()}})

    md += ["", "## Memory accesses (scalar words, all instances)", "",
           "| Layer | Dataflow | " + " | ".join(STORAGE) + " | Array word-hops W/I/O |",
           "| --- | --- | " + " | ".join("---:" for _ in STORAGE) + " | ---: |"]
    for row in rows:
        r = runs[(row["dataflow"], row["layer"])]
        hops = "/".join(f"{r['network'].get(ds, 0) / 1e3:.0f}k" for ds in BITS)
        md.append(f"| {row['layer']} | {row['dataflow']} | " + " | ".join(f"{r['accesses'].get(s, 0):,}" for s in STORAGE) + f" | {hops} |")

    md += ["", "## Tiling (outer to inner; spatial factors in brackets)", "",
           "| Layer | Dataflow | " + " | ".join(STORAGE) + " |", "| --- | --- | " + " | ".join("---" for _ in STORAGE) + " |"]
    for row in rows:
        m = runs[(row["dataflow"], row["layer"])]["map"]
        md.append(f"| {row['layer']} | {row['dataflow']} | " + " | ".join(m.get(s, "") for s in STORAGE) + " |")

    md += ["", "## Coefficient sensitivity: WS energy / OS energy", "",
           "Each energy class is scaled by 0.25x or 4x while the others stay fixed, with mappings fixed.",
           "Values below 1 favour WS.", "",
           "| Layer | Baseline | " + " | ".join(f"{c} x0.25 / x4" for c in [*CLASSES, "Network"]) + " |",
           "| --- | ---: | " + " | ".join("---:" for _ in range(len(CLASSES) + 1)) + " |"]
    for layer in LAYERS:
        if ("ws", layer) not in runs or ("os", layer) not in runs:
            continue
        ws, os_ = class_energy(runs[("ws", layer)]), class_energy(runs[("os", layer)])

        def ratio(cls=None, k=1.0):
            scale = lambda e: sum(v * (k if c == cls else 1.0) for c, v in e.items())
            return scale(ws) / scale(os_)

        md.append(f"| {layer} | {ratio():.2f} | " + " | ".join(f"{ratio(c, 0.25):.2f} / {ratio(c, 4):.2f}" for c in ws) + " |")

    complete = [df for df in DATAFLOWS if all((df, layer) in runs for layer in LAYERS)]
    if complete:
        md += ["", "## Whole network (layers run sequentially on one array)", "",
               "| Dataflow | Cycles | Energy | Energy without MainMemory |", "| --- | ---: | ---: | ---: |"]
        for df in complete:
            layers = [runs[(df, layer)] for layer in LAYERS]
            on_chip = sum(r["total"] - r["energy"]["MainMemory"] for r in layers)
            md.append(f"| {df} | {sum(r['cycles'] for r in layers):,} | {sum(r['total'] for r in layers):,.0f} | {on_chip:,.0f} |")

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.md").write_text("\n".join(md) + "\n")
    with open(out_dir / "summary.csv", "w", newline="") as f:
        fields = sorted({k for row in rows for k in row}, key=lambda k: list(rows[0]).index(k) if k in rows[0] else 99)
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print("\n".join(md))


if __name__ == "__main__":
    main()
