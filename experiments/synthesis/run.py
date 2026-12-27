#!/usr/bin/env python3
"""Vivado experiments for the designs of timeloop/scripts/explore.py and open_search.py. Standard library only.

  run.py list                     every run, and whether it is finished
  run.py simulate [--only RE]     functional check of each distinct module (iverilog, or --simulator verilator or xsim)
  run.py synth    [--only RE]     Vivado implementation; finished runs are skipped, so it can be interrupted
  run.py power    [--only RE]     V4, P: netlist simulation with real Conv2 activity, then post-route power
  run.py collect                  results/synthesis/summary.md and results.csv
  run.py package                  dist/synthesis.tar.gz with everything the Vivado machine needs, and its checksum

`simulate` records its outcome in results/synthesis/simulation.csv.

RE is a regular expression on the run name. Vivado 2026.2 must be on PATH, with a licence for XCZU9EG. Builds go
to build/synthesis/; the small text reports are copied to results/synthesis/."""

import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "shared"))
import plans

VIVADO = "2026.2"  # one version for all runs, so that they can be compared
ROOT = HERE.parents[1]
BUILD, RESULTS = ROOT / "build/synthesis", ROOT / "results/synthesis"
STYLES = ("lut", "split", "chain", "unpacked")


def pe(style, lanes, period, rows=2, cols=2, drains=1, pipe=1, gate=0):
    return {"top": "array_slice", "period": period,
            "generics": {"STYLE": STYLES.index(style), "ROWS": rows, "COLS": cols, "LANES": lanes, "SLOTS": 8, "DRAINS": drains,
                         "PIPE": pipe, "GATE": gate}}


def window(a, b, width, period=5.0):
    return {"top": "feature_window", "period": period, "generics": {"A": a, "B": b, "WIDTH": width}}


DRAINS = {"row": 1, "row2": 2, "row4": 4}


def runs():
    """Only what decides between the shortlisted designs. Everything is implemented at 4 ns; the slack gives the clock."""
    shortlist = json.loads((ROOT / "results/timeloop/explore/shortlist.json").read_text())
    # The array module accumulates in the PEs; other dataflows add along a PE chain into banks and need their own module.
    shortlist = [d for d in shortlist if d["role"] == "candidate" and d["config"]["dataflow"] == "os"]
    out = {f"V1_{style}_9": pe(style, 9, 4.0) for style in STYLES[:3]}
    # DSP packing ablation: the packed cell of RTL V2 with its lanes and slots, against one DSP per product.
    for name, style in (("on", "chain"), ("off", "unpacked")):
        out[f"P_packing_{name}"] = pe(style, 36, 4.0)
        out[f"P_packing_{name}"]["generics"]["SLOTS"] = 16
    for lanes in sorted({d["config"]["lanes"] for d in shortlist} - {9}):
        out[f"V2_chain_{lanes}"] = pe("chain", lanes, 4.0)
    for d in shortlist:
        c, (a, b) = d["config"], d["window"]
        name = "{rows}x{cols}x{lanes}".format(**c)
        out[f"V3_{name}"] = window(a, b, d["bank_bits"], 4.0)
        style = {"cascade": "chain", "dsp4": "split", "lut": "lut"}[c["mult"]]
        out[f"V4_{name}"] = {**pe(style, c["lanes"], 4.0, c["rows"], c["cols"], min(DRAINS[c["drain"]], c["cols"]), pipe=2), "cycles": d["cycles"]}
        out[f"V4_{name}"]["generics"]["SLOTS"] = max(8, 2 * c["slots"])
    for name in plans.PLANS:
        out[f"S_{name}"] = {"top": "shared_array", "period": 4.0, "generics": {}, "plan": name}
    return out


def finished(name):
    return (RESULTS / name / "facts.txt").is_file()


def call(command, log, **kwargs):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w") as handle:
        return subprocess.run([shutil.which(command[0]) or str(command[0]), *map(str, command[1:])], stdout=handle, stderr=subprocess.STDOUT, check=False, **kwargs).returncode


def retain(report, name):
    """Copy a text report into the results without this machine's name and paths."""
    text = re.sub(r"(?m)^\| Host .*\n", "", report.read_text().replace(f"{ROOT}/", ""))
    (RESULTS / name / report.name).write_text(text)


def make_vectors(out, kind, g, tiles):
    command = [sys.executable, HERE / "vectors.py", out, kind]
    for key in ("ROWS", "COLS", "LANES", "SLOTS", "DRAINS"):
        command += [f"--{key.lower()}", g[key]]
    subprocess.run(list(map(str, [*command, "--tiles", tiles])), check=True)


def simulate(selected, simulator, jobs):
    """Each distinct module once, several at a time. Large arrays are cut to four rows, which are copies of one another."""
    modules = {}
    for run in selected.values():
        g = dict(run["generics"])
        if "plan" in run:
            modules[f"shared_array_{run['plan']}"] = (run["top"], {"plan": run["plan"]})
            continue
        if run["top"] == "array_slice":
            g["ROWS"] = min(g["ROWS"], 4)
        modules[run["top"] + "_" + "_".join(f"{k}{v}" for k, v in g.items())] = (run["top"], g)
    with ThreadPoolExecutor(jobs) as pool:
        results = [row for rows in pool.map(lambda item: simulate_module(item[0], *item[1], simulator), modules.items()) for row in rows]
    record = RESULTS / "simulation.csv"
    rows = {tuple(r[:2]): r for r in csv.reader(record.open())} if record.is_file() else {("module", "vectors"): ["module", "vectors", "result"]}
    rows |= {tuple(r[:2]): r for r in results}
    RESULTS.mkdir(parents=True, exist_ok=True)
    with record.open("w", newline="") as handle:
        csv.writer(handle, lineterminator="\n").writerows(rows.values())
    return [f"{r[0]} {r[1]}" for r in results if not r[2].startswith("PASS")]


def simulate_module(label, top, g, simulator):
    folder, bench = BUILD / "sim" / label, "tb_" + top
    if top == "shared_array":
        return simulate_shared(label, folder, g["plan"])
    sources = [*sorted((HERE / "rtl").glob("*.sv")), HERE / f"tb/{bench}.sv"]
    if simulator == "verilator":
        code = call(["verilator", "--binary", "--timing", "-Wno-fatal", "--top-module", bench, *(f"-G{k}={v}" for k, v in g.items()),
                     "--Mdir", folder / "obj", *sources], folder / "compile.log")
        command = [folder / f"obj/V{bench}"]
    elif simulator == "xsim":
        folder.mkdir(parents=True, exist_ok=True)
        code = (call(["xvlog", "-sv", *sources], folder / "compile.log", cwd=folder)
                or call(["xelab", "-relax", bench, *(a for k, v in g.items() for a in ("-generic_top", f"{k}={v}")), "-s", "rtl"], folder / "elaborate.log", cwd=folder))
        command = ["xsim", "rtl", "-R"]
    else:
        code = call(["iverilog", "-g2012", "-Wall", "-Wno-timescale", "-s", bench, *(f"-P{bench}.{k}={v}" for k, v in g.items()),
                     "-o", folder / "sim.vvp", *sources], folder / "compile.log")
        command = ["vvp", folder / "sim.vvp"]
    if code:
        print(f"FAIL {label}: see {folder / 'compile.log'}", flush=True)
        return [[label, "compile", "FAIL"]]
    results = []
    for kind in ("extreme", "random", "conv2") if top == "array_slice" else ("windows",):
        if kind != "windows":
            make_vectors(folder, kind, g, 18)
        log = folder / f"{kind}.log"
        code = call([*command, *(["-testplusarg", f"DIR={folder}"] if simulator == "xsim" else [f"+DIR={folder}"])], log, cwd=folder)
        detail = next((line for line in log.read_text().splitlines() if "PASS" in line or "FATAL" in line), "no result")
        ok = code == 0 and detail.startswith("PASS")
        results.append([label, kind, detail if ok else f"FAIL {detail}"])
        print(f"{'ok  ' if ok else 'FAIL'} {label} {kind}: {detail}", flush=True)
    return results


def simulate_shared(label, folder, plan):
    """All five layers of the trained network on a full-size array. Needs Verilator and a C++ compiler; Icarus takes too long here."""
    design = plans.Design(plan)
    plans.write_rtl(design, folder)
    plans.write_vectors(design, folder)
    if call(["verilator", "--binary", "--timing", "--output-split", 8000, "--output-split-cfuncs", 800, "-Wno-fatal", "-Wno-WIDTH", "-Wno-UNOPTFLAT", "-j", 2,
             "-MAKEFLAGS", "OPT_FAST=-O1 OPT_SLOW=-O0 OPT_GLOBAL=-O1 VM_PCH=0", "--top-module", "tb_shared_array", "--Mdir", folder / "obj",
             *shared_sources(folder), HERE / "shared/tb/tb_shared_array.sv"], folder / "compile.log"):
        print(f"FAIL {label}: see {folder / 'compile.log'}", flush=True)
        return [[label, "compile", "FAIL"]]
    code = call([folder / "obj/Vtb_shared_array", f"+DIR={folder}"], folder / "network.log")
    detail = next((line for line in (folder / "network.log").read_text().splitlines() if "PASS" in line or "Fatal" in line or "%Error" in line), "no result")
    ok = code == 0 and detail.startswith("PASS")
    print(f"{'ok  ' if ok else 'FAIL'} {label} network: {detail}", flush=True)
    return [[label, "network", detail if ok else f"FAIL {detail}"]]


def shared_sources(generated):
    """Files of a shared_array build in compile order; `generated` holds the output of plans.py rtl."""
    return [generated / "plan_pkg.sv", *(HERE / f"rtl/{n}.sv" for n in ("accumulator", "sum_tree", "pe_group")), generated / "routes.sv", *sorted((HERE / "shared/rtl").glob("*.sv"))]


def check_vivado(any_version):
    if not shutil.which("vivado"):
        sys.exit("vivado is not on PATH: source <Vivado>/settings64.sh first")
    text = subprocess.run(["vivado", "-version"], capture_output=True, text=True, check=False).stdout
    if VIVADO not in text and not any_version:
        sys.exit(f"these runs are meant for Vivado {VIVADO}; found: {(text.splitlines() or ['nothing'])[0]}. --any-version overrides")


def synth(selected):
    failed = []
    for name, run in selected.items():
        if finished(name):
            continue
        work = BUILD / name
        shutil.rmtree(work, ignore_errors=True)
        print("running", name, flush=True)
        if "plan" in run:
            plans.write_rtl(plans.Design(run["plan"]), work / "generated")
        code = call(["vivado", "-mode", "batch", "-nojournal", "-log", work / "vivado.log", "-source", HERE / "tcl/implement.tcl", "-tclargs",
                     work, run["top"], run["period"], *([f"GENERATED={work / 'generated'}"] if "plan" in run else []), *(f"{k}={v}" for k, v in run["generics"].items())], work / "console.log", cwd=ROOT)
        if code or not (work / "facts.txt").is_file():
            print("FAILED", name, "see", work / "console.log", flush=True)
            failed.append(name)
            continue
        (RESULTS / name).mkdir(parents=True, exist_ok=True)
        for report in (*work.glob("*.rpt"), work / "facts.txt"):
            retain(report, name)
    return failed


def power(selected):
    failed = []
    for name, run in selected.items():
        if not name.startswith(("V4_", "P_")) or (RESULTS / name / "power.rpt").is_file():
            continue
        work = BUILD / name
        if not (work / "post_route.dcp").is_file():
            print("FAILED", name, "run synth first", flush=True)
            failed.append(name)
            continue
        print("power", name, flush=True)
        sim = work / "xsim"
        g = run["generics"]
        make_vectors(sim, "conv2", g, 256 // (g["SLOTS"] // 2 * g["COLS"]))  # every pixel of Conv2 once
        glbl = Path(shutil.which("vivado")).resolve().parents[1] / "data/verilog/src/glbl.v"
        # xsim renames a top module with overridden parameters, and the activity is logged by path: set the defaults instead.
        bench = re.sub(r"(parameter (?:int|bit) (\w+) = )\d+", lambda m, g=g: f"{m[1]}{g[m[2]]}", (HERE / "tb/tb_array_slice.sv").read_text())
        (sim / "tb_array_slice.sv").write_text(bench)
        steps = [
            (["vivado", "-mode", "batch", "-nojournal", "-nolog", "-source", HERE / "tcl/netlist.tcl", "-tclargs", work], ROOT),
            (["xvlog", work / "funcsim.v", glbl], sim),
            (["xvlog", "-sv", "-d", "NETLIST", sim / "tb_array_slice.sv"], sim),
            (["xelab", "tb_array_slice", "glbl", "-L", "unisims_ver", "-L", "secureip", "-debug", "typical", "-s", "net"], sim),
            (["env", f"SAIF={sim / 'net.saif'}", "xsim", "net", "-testplusarg", f"DIR={sim}", "-tclbatch", HERE / "tcl/saif.tcl"], sim),
            (["vivado", "-mode", "batch", "-nojournal", "-nolog", "-source", HERE / "tcl/power.tcl", "-tclargs", work, sim / "net.saif"], ROOT)]
        for i, (command, cwd) in enumerate(steps):
            log = work / f"power{i}.log"
            if call(command, log, cwd=cwd) or (i == 4 and "PASS" not in log.read_text()):
                print("FAILED", name, "see", log, flush=True)
                failed.append(name)
                break
        else:
            for report in work.glob("power*.rpt"):
                retain(report, name)
    return failed


def expected_dsps(g):
    """DSPs, and DSPs that must continue a cascade, if Vivado builds what the RTL describes."""
    if "plan" in g:
        d = plans.Design(g["plan"])
        return d.cells * d.lanes, d.cells * (d.lanes - -(-d.lanes // d.plan["chain"]))
    if g["STYLE"] == 0:
        return 0, 0
    groups = g["ROWS"] * g["COLS"] // 4 * (4 if g["STYLE"] == 3 else 1)
    return groups * g["LANES"], groups * (g["LANES"] - -(-g["LANES"] // 9)) if g["STYLE"] >= 2 else 0


def predicted_pe_luts(g):
    """The model's LUTs per PE (fpga_model.resources, explore.cascade_pe) without input skew, which sits at the array edge here."""
    lanes, slots = g["LANES"], g["SLOTS"] // 2
    store = 18 + 18 * -(-slots // 4) + 4
    if g["STYLE"] >= 2:
        chains = -(-lanes // 9)
        return chains * 11 + (chains - 1) * 13 + store
    return lanes * (22 if g["STYLE"] == 0 else 6) + (lanes - 1) * 10 + store


def instance_luts(name, instance):
    """Total LUTs of all instances with this name in the hierarchical utilization report."""
    total, column = 0, None
    for line in (RESULTS / name / "utilization_hierarchy.rpt").read_text().splitlines():
        cells = [c.strip() for c in line.split("|")]
        if "Total LUTs" in cells:
            column = cells.index("Total LUTs")
        elif column and len(cells) > column and cells[1].split(".")[-1] == instance:
            total += int(cells[column])
    return total


def shared_blocks(name):
    """LUTs and registers of the parts of a shared_array, from the hierarchical report."""
    blocks = {"cells": "u_pe", "input_mux": "u_inputs", "input_memory": "u_features", "weight_memory": "u_weights", "weight_route": "u_weight_route", "control": "u_nest"}
    return {f"{part}_lut": instance_luts(name, instance) for part, instance in blocks.items()}


def simulated_cycles(plan):
    """Cycles of the five layers in simulation, summed."""
    record = RESULTS / "simulation.csv"
    for label, _, result in csv.reader(record.open()) if record.is_file() else []:
        if label == f"shared_array_{plan}" and result.startswith("PASS cycles="):
            return sum(map(int, result.split("=")[1].split("/")))
    return None


def collect(selected):
    rows = []
    for name, run in selected.items():
        if not finished(name):
            continue
        facts = dict(line.split(" ", 1) for line in (RESULTS / name / "facts.txt").read_text().splitlines())
        g, period, wns = run["generics"], float(facts["period_ns"]), float(facts["wns_ns"])
        row = {"run": name, "period_ns": period, "wns_ns": wns, "fmax_mhz": round(1000 / (period - wns)), "lut": round(float(facts["lut"])),
               "lut_memory": round(float(facts["lut_memory"])), "ff": round(float(facts["ff"])), "bram36": float(facts["bram36"]), "dsp": int(facts["dsp"]),
               "multipliers": "", "lut_per_multiplier": "", "pe_lut_per_multiplier": "", "dsp_as_expected": "", "dynamic_w": "", "pj_per_mac": "", "predicted_pe_lut_per_multiplier": "",
               "image_us": "", "cells_lut": "", "input_mux_lut": "", "input_memory_lut": "", "weight_memory_lut": "", "weight_route_lut": "", "control_lut": "", "problems": ""}
        problems = [text for text, bad in (("timing not met", wns < 0), ("hold violated", float(facts["whs_ns"]) < 0),
                                           ("routing errors", facts["routing_errors"] != "0")) if bad]
        if run["top"] == "array_slice":
            n = g["ROWS"] * g["COLS"] * g["LANES"]
            dsps, chained = expected_dsps(g)
            good = (int(facts["dsp"]), int(facts["dsp_chained"])) == (dsps, chained) and int(facts["dsp_pipelined"]) == dsps
            row |= {"multipliers": n, "lut_per_multiplier": round(row["lut"] / n, 2),
                    "pe_lut_per_multiplier": round(instance_luts(name, "u_pe") / n, 2), "dsp_as_expected": "yes" if good else "NO"}
            if not good:
                problems.append(f"expected {dsps} DSPs, {chained} chained, all with MREG and PREG; got {facts['dsp']}, {facts['dsp_chained']}, "
                                f"{facts['dsp_pipelined']}")
            row["predicted_pe_lut_per_multiplier"] = round(predicted_pe_luts(g) / g["LANES"], 2)
            if "cycles" in run:
                row["image_us"] = round(run["cycles"] / row["fmax_mhz"], 2)
            report = RESULTS / name / "power.rpt"
            if report.is_file():
                row["dynamic_w"] = float(re.search(r"\| Dynamic \(W\)\s*\|\s*([\d.]+)", report.read_text())[1])
                row["pj_per_mac"] = round(row["dynamic_w"] * period / n * 1000, 3)  # every multiplier is busy in Conv2
        if "plan" in run:
            d = plans.Design(run["plan"])
            dsps, chained = expected_dsps({"plan": run["plan"]})
            good = (int(facts["dsp"]), int(facts["dsp_chained"]), int(facts["dsp_pipelined"])) == (dsps, chained, dsps)
            row |= {"multipliers": d.cells * d.lanes * 4, "lut_per_multiplier": round(row["lut"] / (d.cells * d.lanes * 4), 2), "dsp_as_expected": "yes" if good else "NO", **shared_blocks(name)}
            if not good:
                problems.append(f"expected {dsps} DSPs, {chained} chained; got {facts['dsp']}, {facts['dsp_chained']}, {facts['dsp_pipelined']} with MREG and PREG")
            if cycles := simulated_cycles(run["plan"]):
                row["image_us"] = round(cycles / row["fmax_mhz"], 2)
        row["problems"] = "; ".join(problems)
        rows.append(row)
    if not rows:
        print("no finished runs yet")
        return
    with (RESULTS / "results.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    text = ["# Synthesis experiments", "",
            ("Generated by `experiments/synthesis/run.py collect`. Post-route, out of context, `xczu9eg-ffvb1156-2-e`. `fmax_mhz` is 1000 / (period - WNS): an "
             "estimate unless a run at that period meets timing. `image_us` is modelled cycles / `fmax_mhz`."), "",
            f"**{len(rows)} of {len(selected)} runs finished.**", "", "| " + " | ".join(rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |",
            *("| " + " | ".join(str(v) for v in r.values()) + " |" for r in rows)]
    (RESULTS / "summary.md").write_text("\n".join(text) + "\n")
    print(f"{len(rows)} runs; wrote {RESULTS / 'summary.md'}")


def package():
    """Sources, run list, simulation record and vectors under one folder; unpack anywhere, no other part of the repository is needed."""
    archive = ROOT / "dist/synthesis.tar.gz"
    archive.parent.mkdir(exist_ok=True)
    keep = lambda info: None if "__pycache__" in info.name else info
    with tarfile.open(archive, "w:gz") as tar:
        for part in ("experiments/synthesis", "results/timeloop/explore/shortlist.json", "results/synthesis/simulation.csv", "artifacts/seed42-v1/hw"):
            tar.add(ROOT / part, f"synthesis/{part}", filter=keep)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n")
    print(f"wrote {archive}, {archive.stat().st_size / 1e6:.1f} MB")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["list", "simulate", "synth", "power", "collect", "package"])
    parser.add_argument("--only", default=".", help="regular expression on the run name")
    parser.add_argument("--simulator", choices=["iverilog", "verilator", "xsim"], default="iverilog")
    parser.add_argument("--jobs", type=int, default=2, help="simulations at a time")
    parser.add_argument("--any-version", action="store_true", help=f"accept another Vivado version than {VIVADO}")
    args = parser.parse_args()
    if args.command == "package":
        package()
        return
    selected = {k: v for k, v in runs().items() if re.search(args.only, k)}
    if args.command == "list":
        for name, run in selected.items():
            print("done" if finished(name) else "    ", name, run["top"], f"{run['period']:g} ns", *(f"{k}={v}" for k, v in run["generics"].items()))
        print(len(selected), "runs")
        return
    if args.command == "collect":
        collect(selected)
        return
    if args.command != "simulate":
        check_vivado(args.any_version)
    failed = simulate(selected, args.simulator, args.jobs) if args.command == "simulate" else {"synth": synth, "power": power}[args.command](selected)
    if args.command == "synth":
        collect(runs())
    if failed:
        sys.exit(f"{len(failed)} failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
