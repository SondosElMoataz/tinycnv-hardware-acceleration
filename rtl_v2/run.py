#!/usr/bin/env python3
"""Simulation, Vivado implementation and results of the accelerator on the XCZU9EG. Standard library only.

  run.py simulate                 all golden images on the RTL, pauses, resets and the threshold unit (needs Verilator 5)
  run.py size    [--period 4.0]   Vivado synthesis only: does it fit the chip?
  run.py synth   [--period 4.0]   placed and routed, with timing
  run.py power   [--period 4.0]   netlist simulation of real images, then power with that activity
  run.py report  [--period 4.0]   results/rtl_v2/<period>ns/results.json
  run.py package                  dist/rtl_v2.tar.gz with everything the Vivado machine needs

Builds go to build/rtl_v2/. Vivado 2026.2 must be on PATH for size, synth and power."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import generate
import plans

VIVADO = "2026.2"  # the release of the other results in this repository
UNITS = ROOT / "experiments/synthesis"
BUILD, RESULTS = ROOT / "build/rtl_v2", ROOT / "results/rtl_v2"
GENERATED, VECTORS = BUILD / "generated", BUILD / "vectors"
IMAGES = 16
# Resources of the XCZU9EG and the share that AMD's methodology recommends as an upper limit.
CHIP = {"CLB LUTs": (274080, 70), "CLB Registers": (548160, 50), "Block RAM Tile": (912, 80), "DSPs": (2520, 80)}
MACS = sum(m * c * p * q * k * k for m, c, p, q, k in plans.LAYERS.values())


def sources():
    return [GENERATED / "plan_pkg.sv", GENERATED / "system_pkg.sv", GENERATED / "routes.sv", *(UNITS / f"rtl/{n}.sv" for n in ("accumulator", "sum_tree", "pe_group")),
            *(UNITS / f"shared/rtl/{n}.sv" for n in ("loop_nest", "weight_store")), *sorted(HERE.glob("*.sv"))]


def call(command, log, cwd=ROOT, env=None):
    """Runs a step with its output in a log file; stops with the first errors when it fails."""
    log.parent.mkdir(parents=True, exist_ok=True)
    if not shutil.which(str(command[0])):
        sys.exit(f"{command[0]} is not on PATH")
    with log.open("w") as handle:
        code = subprocess.run([*map(str, command)], stdout=handle, stderr=subprocess.STDOUT, check=False, cwd=cwd, env={**os.environ, **(env or {})}).returncode
    if code:
        lines = [line for line in log.read_text(errors="replace").splitlines() if re.search("error|fatal", line, re.IGNORECASE)]
        sys.exit("\n".join([f"FAILED: see {log}", *lines[:8]]))
    return log.read_text(errors="replace")


def passed(text, what):
    line = next((line for line in text.splitlines() if line.startswith("PASS")), None)
    if line is None:
        sys.exit(f"FAILED: {what} did not pass")
    print(f"{what}: {line}", flush=True)
    return dict(re.findall(r"(\w+)=\s*(\S+)", line))


def simulate():
    design = generate.Accelerator()
    generate.write_system(design, GENERATED)
    generate.write_vectors(design, VECTORS, IMAGES)
    common = ["verilator", "--binary", "--timing", "-Wno-fatal", "-Wno-WIDTH", "-Wno-UNOPTFLAT", "-Wno-TIMESCALEMOD"]
    unit, top = BUILD / "sim_threshold", BUILD / "sim"
    call([*common, "--top-module", "tb_threshold_unit", "--Mdir", unit, HERE / "threshold_unit.sv", HERE / "tb/tb_threshold_unit.sv"], unit / "compile.log")
    passed(call([unit / "Vtb_threshold_unit"], unit / "run.log"), "threshold unit")
    call([*common, "--output-split", 8000, "--output-split-cfuncs", 800, "-j", min(4, os.cpu_count() or 1), "-MAKEFLAGS", "OPT_FAST=-O1 OPT_SLOW=-O0 OPT_GLOBAL=-O1 VM_PCH=0",
          "--top-module", "tb_accelerator", "--Mdir", top, *sources(), HERE / "tb/tb_accelerator.sv"], top / "compile.log")

    def bench(name, *arguments):
        return name, call([top / "Vtb_accelerator", f"+DIR={VECTORS}", *arguments], top / f"{name}.log")

    # Reset while Conv1 fills the pipeline, at its last lines, during write-back and in a later layer.
    cases = [("images", f"+IMAGES={IMAGES}"), ("pauses", "+IMAGES=4", "+GAPS=1"), *((f"reset_{n}", "+IMAGES=2", f"+RESET={n}") for n in (1, 33, 295, 310, 330, 700, 1070))]
    with ThreadPoolExecutor(2) as pool:
        logs = dict(pool.map(lambda case: bench(*case), cases))
    facts = {name: passed(text, name) for name, text in logs.items()}["images"]
    first, last = re.search(r"first image: (\d+) cycles from the first pixel, (\d+) from the last", logs["images"]).groups()
    record = {"tool": "Verilator, RTL", "images": int(facts["images"]), "sums_checked": int(facts["sums"]), "buffer_words_checked": int(facts["words"]),
              "first_pixel_to_logits_cycles": int(first), "last_pixel_to_logits_cycles": int(last), "compute_cycles": int(facts["latency"]),
              "interval_cycles": int(facts["interval"]), "layer_cycles": facts["layers"]}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "simulation.json").write_text(json.dumps(record, indent=2) + "\n")


def check_vivado():
    if not shutil.which("vivado"):
        sys.exit("vivado is not on PATH: source <Vivado>/settings64.sh first")
    text = subprocess.run(["vivado", "-version"], capture_output=True, text=True, check=False).stdout
    if VIVADO not in text:
        print(f"warning: the other results were made with Vivado {VIVADO}; found {(text.splitlines() or ['nothing'])[0]}", flush=True)


def folder(period, stage="full"):
    return f"{period:g}ns" + ("_size" if stage == "synth" else "")


def implement(period, stage):
    check_vivado()
    generate.write_system(generate.Accelerator(), GENERATED)
    work = BUILD / folder(period, stage)
    shutil.rmtree(work, ignore_errors=True)
    call(["vivado", "-mode", "batch", "-nojournal", "-log", work / "vivado.log", "-source", HERE / "vivado/implement.tcl", "-tclargs", work, period, stage, *sources()], work / "console.log")
    keep(work, period, stage, "facts.txt", "timing_summary.rpt", "critical_paths.rpt", "utilization.rpt", "utilization_hierarchy.rpt")
    summary(period, stage)


def portable(text):
    """A report without host name, command line and local paths."""
    return "".join(line.replace(f"{ROOT}/", "") for line in text.splitlines(keepends=True) if not re.match(r"\|\s*(Host|Command)\s*:", line))


def keep(work, period, stage, *names):
    (RESULTS / folder(period, stage)).mkdir(parents=True, exist_ok=True)
    for name in names:
        (RESULTS / folder(period, stage) / name).write_text(portable((work / name).read_text(errors="replace")))


def power(period):
    check_vivado()
    work = BUILD / folder(period)
    if not (work / "post_route.dcp").is_file():
        sys.exit("run synth with the same period first")
    generate.write_vectors(generate.Accelerator(), VECTORS, IMAGES)
    sim, vivado = work / "xsim", ["vivado", "-mode", "batch", "-nojournal", "-nolog", "-source"]
    sim.mkdir(exist_ok=True)
    glbl = Path(shutil.which("vivado")).resolve().parents[1] / "data/verilog/src/glbl.v"
    call([*vivado, HERE / "vivado/netlist.tcl", "-tclargs", work], work / "netlist.log")
    call(["xvlog", work / "funcsim.v", glbl], sim / "netlist.log", sim)
    call(["xvlog", "-sv", "-d", "NETLIST", GENERATED / "plan_pkg.sv", HERE / "tb/tb_accelerator.sv"], sim / "bench.log", sim)
    call(["xelab", "tb_accelerator", "glbl", "-L", "unisims_ver", "-L", "secureip", "-debug", "typical", "-s", "net"], sim / "elaborate.log", sim)
    saif = sim / "activity.saif"
    text = call(["xsim", "net", "-testplusarg", f"DIR={VECTORS}", "-testplusarg", "IMAGES=3", "-testplusarg", "PAUSE=1", "-testplusarg", f"PERIOD_PS={round(period * 1000)}",
                 "-tclbatch", HERE / "vivado/saif.tcl"], sim / "run.log", sim, {"SAIF": str(saif)})
    passed(text, "netlist")
    call([*vivado, HERE / "vivado/power.tcl", "-tclargs", work, saif], work / "power.log")
    keep(work, period, "full", "power.rpt", "power_hierarchy.rpt")


def rows(text):
    for line in text.splitlines():
        if line.startswith("|"):
            yield [cell.strip() for cell in line.strip().strip("|").split("|")]


def used_resources(text):
    out = {}
    for cells in rows(text):
        name = cells[0].rstrip("*")
        if name in CHIP and name not in out and len(cells) > 1 and re.fullmatch(r"[\d.]+", cells[1]):
            out[name] = float(cells[1])
    if set(out) != set(CHIP):
        sys.exit(f"utilization.rpt lacks {sorted(set(CHIP) - set(out))}")
    return out


def summary(period, stage):
    """Prints size against the chip and timing; returns the facts."""
    source = RESULTS / folder(period, stage)
    facts = dict(line.split(maxsplit=1) for line in (source / "facts.txt").read_text().splitlines())
    used = used_resources((source / "utilization.rpt").read_text())
    for name, (available, limit) in CHIP.items():
        share = 100 * used[name] / available
        print(f"{name:15} {used[name]:9g} of {available} = {share:5.1f}% (limit {limit}%){'' if share <= limit else '  OVER THE LIMIT'}")
    expected = plans.PLANS[generate.PLAN]["array"]
    if used["DSPs"] != expected[0] * expected[1] * expected[2] // 4:
        print(f"warning: {expected[0] * expected[1] * expected[2] // 4} DSPs expected; the DSP description was not inferred as intended")
    wns = float(facts["wns_ns"])
    print(f"setup slack {wns:+.3f} ns, hold slack {float(facts['whs_ns']):+.3f} ns at {period:g} ns; about {1000 / (period - wns):.0f} MHz" + ("" if stage == "full" else " (before placement)"))
    if stage == "full" and wns < 0:
        print(f"timing is not met: repeat with --period {period - wns + 0.1:.1f}")
    return facts, used


def report(period):
    source, sim = RESULTS / folder(period), json.loads((RESULTS / "simulation.json").read_text())
    facts, used = summary(period, "full")
    if float(facts["wns_ns"]) < 0 or float(facts["whs_ns"]) < 0 or facts["routing_errors"] != "0":
        sys.exit("no results: timing is not met or the routing has errors")
    latency, interval = sim["first_pixel_to_logits_cycles"] * period * 1e-6, sim["interval_cycles"] * period * 1e-6  # ms
    out = {"implementation": facts, "simulation": sim, "clock_mhz": 1000 / period,
           "batch1": {"latency_ms": latency, "fps": 1000 / latency}, "steady_state": {"interval_ms": interval, "fps": 1000 / interval},
           "utilization": {n: {"used": used[n], "available": a, "percent": round(100 * used[n] / a, 2)} for n, (a, _) in CHIP.items()},
           "conventions": {"batch1": "first pixel to logits from idle x implemented clock period; fps = 1000 / latency; energy = power x latency",
                           "steady_state": "images streamed back to back, the next one loading during computation; energy = power x interval",
                           "power": "Vivado post-route on-chip power, activity of real images streamed through the routed netlist; also used for batch1",
                           "ops": "2 x multiply-accumulates of the network"}}
    if (source / "power.rpt").is_file():
        text = (source / "power.rpt").read_text()
        names = {"Total On-Chip Power (W)": "total_w", "Dynamic (W)": "dynamic_w", "Device Static (W)": "static_w", "Confidence Level": "confidence", "Design Nets Matched": "nets_matched"}
        found = {names[c[0]]: c[1] for c in rows(text) if len(c) > 1 and c[0] in names}
        out["power"] = {k: float(v) if k.endswith("_w") else v for k, v in found.items()}
        for point, time in ((out["batch1"], latency), (out["steady_state"], interval)):
            point["energy_mj"] = out["power"]["total_w"] * time
            point["gops_per_watt"] = 2 * MACS / (point["energy_mj"] * 1e-3) / 1e9
    else:
        print("no power.rpt: run power for energy per image")
    (source / "results.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: v for k, v in out.items() if not isinstance(v, dict) or k in ("power", "batch1", "steady_state")}, indent=2))


def package():
    archive = ROOT / "dist/rtl_v2.tar.gz"
    archive.parent.mkdir(exist_ok=True)
    units = [p.relative_to(ROOT) for p in sources() if UNITS in p.parents]
    with tarfile.open(archive, "w:gz") as tar:
        for part in ("rtl_v2", "experiments/synthesis/shared/plans.py", *units, "results/rtl_v2/simulation.json", "artifacts/seed42-v1/hw"):
            tar.add(ROOT / part, f"rtl_v2_package/{part}", filter=lambda info: None if "__pycache__" in info.name else info)
    archive.with_name(archive.name + ".sha256").write_text(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n")
    print(f"wrote {archive}, {archive.stat().st_size / 1e6:.1f} MB")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["simulate", "size", "synth", "power", "report", "package"])
    parser.add_argument("--period", type=float, default=4.0, help="clock period in ns")
    args = parser.parse_args()
    if args.command in ("size", "synth"):
        implement(args.period, "synth" if args.command == "size" else "full")
    elif args.command in ("power", "report"):
        {"power": power, "report": report}[args.command](args.period)
    else:
        {"simulate": simulate, "package": package}[args.command]()


if __name__ == "__main__":
    main()
