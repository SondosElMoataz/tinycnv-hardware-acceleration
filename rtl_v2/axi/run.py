#!/usr/bin/env python3
"""Simulation, implementation and results of the accelerator with its DMA path to external memory. Standard library only.

  run.py build                 generate the AXI DMA and elaborate the RTL simulation
  run.py simulate [--only RE]  the cases below, memory to memory; each result is saved as soon as it is known
  run.py synth                 synthesis, placement and routing in stages (--from opt|place|route resumes)
  run.py power                 the routed netlist on golden images, then power with that activity
  run.py report                results/rtl_v2_axi/results.json

Everything needs Vivado 2026.2 on PATH; simulations run in XSim. Builds go to --build, reports to results/rtl_v2_axi/. The core's own
results in results/rtl_v2/ are only read."""

import argparse
import json
import re
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run as core

ROOT, RESULTS = core.ROOT, core.ROOT / "results/rtl_v2_axi"
PERIOD = 4.0
LIBRARIES = ["xil_defaultlib", "axi_dma_v7_1_39", "axi_datamover_v5_1_39", "axi_sg_v4_1_21", "lib_pkg_v1_0_4", "lib_fifo_v1_0_21", "lib_srl_fifo_v1_0_4",
             "lib_cdc_v1_0_3", "unisims_ver", "xpm"]
# output_blocked is long enough to fill the DMA's own buffer too, so that the adapter has to refuse images.
# Arguments of tb_accelerator_dma. The default memory answers after 40 cycles (160 ns) at the full 64 bits per cycle.
CASES = {
    "baseline": {"IMAGES": 16},
    "random_stalls": {"IMAGES": 16, "RANDOM": 1},
    "output_blocked": {"IMAGES": 64, "HOLD": 80000},
    "batch1": {"IMAGES": 1},
    "no_overlap": {"IMAGES": 8, "SERIAL": 1},
    "reload_network": {"IMAGES": 3, "RELOAD": 1},
    **{f"rate_{r}": {"IMAGES": 7, "RATE": r} for r in (75, 60, 50, 45, 40, 25)},
    **{f"latency_{n}": {"IMAGES": 7, "LATENCY": n} for n in (100, 200, 400, 800)},
}


def elaborate():
    return ["xelab", "-relax", *(a for name in LIBRARIES for a in ("-L", name))]


def build_simulation(build):
    if not (build / "ip/axi_dma_0/axi_dma_0.xci").is_file():
        core.call(["vivado", "-mode", "batch", "-nojournal", "-nolog", "-source", HERE / "vivado/ip.tcl", "-tclargs", build / "ip"], build / "ip.log")
    design = core.generate.Accelerator()
    core.generate.write_system(design, core.GENERATED)
    core.generate.write_vectors(design, core.VECTORS, core.IMAGES)
    sim = build / "sim"
    core.call(["xvhdl", "-work", "xil_defaultlib", build / "ip/axi_dma_0/sim/axi_dma_0.vhd"], sim / "dma.log", sim)
    core.call(["xvlog", "-sv", "-work", "xil_defaultlib", *sources(), HERE / "tb/tb_accelerator_dma.sv"], sim / "rtl.log", sim)
    core.call(["xvlog", "-work", "xil_defaultlib", glbl()], sim / "glbl.log", sim)
    core.call([*elaborate(), "xil_defaultlib.tb_accelerator_dma", "xil_defaultlib.glbl", "-s", "rtl"], sim / "elaborate.log", sim)


def sources():
    return [*core.sources(), *sorted(HERE.glob("*.sv"))]


def glbl():
    return Path(shutil.which("vivado")).resolve().parents[1] / "data/verilog/src/glbl.v"


def plusargs(arguments):
    return [a for k, v in {"DIR": core.VECTORS, **arguments}.items() for a in ("-testplusarg", f"{k}={v}")]


def save(name, arguments, facts, lock=threading.Lock()):  # noqa: B008 - one lock for all threads
    with lock:
        RESULTS.mkdir(parents=True, exist_ok=True)
        path = RESULTS / "simulation.json"
        record = json.loads(path.read_text()) if path.is_file() else {"tool": "XSim, RTL with the AXI DMA; memory model of tb_accelerator_dma.sv", "clock_mhz": 1000 / PERIOD, "cases": {}}
        record["cases"][name] = {"arguments": arguments, **{k: int(v) for k, v in facts.items()}}
        record["cases"] = {n: record["cases"][n] for n in CASES if n in record["cases"]}
        path.write_text(json.dumps(record, indent=2) + "\n")


def simulate_case(build, name):
    """Each case in its own directory: parallel xsim runs of one snapshot overwrite each other's options."""
    work, sim = build / "sim/cases" / name, build / "sim"
    shutil.rmtree(work, ignore_errors=True)
    (work / "xsim.dir").mkdir(parents=True)
    shutil.copytree(sim / "xsim.dir/rtl", work / "xsim.dir/rtl")
    (work / "xsim.dir/xil_defaultlib").symlink_to(sim / "xsim.dir/xil_defaultlib")
    text = core.call(["xsim", "rtl", "-R", *plusargs(CASES[name])], work / "run.txt", work)
    facts = core.passed(text, name)
    if int(facts["images"]) != CASES[name]["IMAGES"]:
        sys.exit(f"FAILED: {name} ran with other arguments")
    save(name, CASES[name], facts)


def implement(build, first):
    work = build / f"{PERIOD:g}ns"
    stages = ["synth", "opt", "place", "route"]
    for stage in stages[stages.index(first):]:
        print(stage, flush=True)
        core.call(["vivado", "-mode", "batch", "-nojournal", "-log", work / f"{stage}.log", "-source", HERE / "vivado/stage.tcl", "-tclargs", work, PERIOD, stage,
                   build / "ip/axi_dma_0/axi_dma_0.xci", *(sources() if stage == "synth" else [])], work / f"{stage}.console")
    keep(work, "facts.txt", "timing_summary.rpt", "critical_paths.rpt", "utilization.rpt", "utilization_hierarchy.rpt")


def keep(work, *names):
    target = RESULTS / f"{PERIOD:g}ns"
    target.mkdir(parents=True, exist_ok=True)
    for name in names:
        (target / name).write_text(core.portable((work / "reports_full" / name).read_text(errors="replace")).replace(f"{work}/", ""))


def power(build):
    work = build / f"{PERIOD:g}ns"
    sim = work / "xsim"
    sim.mkdir(exist_ok=True)
    vivado = ["vivado", "-mode", "batch", "-nojournal", "-nolog", "-source"]
    core.call([*vivado, HERE.parent / "vivado/netlist.tcl", "-tclargs", work], work / "netlist.log")
    core.call(["xvlog", work / "funcsim.v", glbl()], sim / "netlist.log", sim)
    core.call(["xvlog", "-sv", HERE / "tb/tb_accelerator_dma.sv"], sim / "bench.log", sim)
    core.call(["xelab", "tb_accelerator_dma", "glbl", "-L", "unisims_ver", "-L", "secureip", "-debug", "typical", "-s", "net"], sim / "elaborate.log", sim)
    saif = sim / "activity.saif"
    text = core.call(["xsim", "net", *plusargs({"IMAGES": 6, "PAUSE": 1, "PERIOD_PS": round(PERIOD * 1000)}), "-tclbatch", HERE / "vivado/saif.tcl"], sim / "run.txt", sim, {"SAIF": str(saif)})
    facts = core.passed(text, "routed netlist")
    (RESULTS / f"{PERIOD:g}ns/netlist_simulation.json").write_text(json.dumps({k: int(v) for k, v in facts.items()}, indent=2) + "\n")
    core.call([*vivado, HERE / "vivado/power.tcl", "-tclargs", work, saif], work / "power.log")
    keep(work, "power.rpt", "power_hierarchy.rpt")


def report():
    source = RESULTS / f"{PERIOD:g}ns"
    facts = dict(line.split(maxsplit=1) for line in (source / "facts.txt").read_text().splitlines())
    if float(facts["wns_ns"]) < 0 or float(facts["whs_ns"]) < 0 or facts["routing_errors"] != "0":
        sys.exit("no results: timing is not met or the routing has errors")
    used = core.used_resources((source / "utilization.rpt").read_text())
    cases = json.loads((RESULTS / "simulation.json").read_text())["cases"]
    latency, interval = cases["batch1"]["total"] * PERIOD * 1e-6, cases["baseline"]["interval"] * PERIOD * 1e-6
    out = {"implementation": facts, "utilization": {n: {"used": used[n], "percent": round(100 * used[n] / a, 2)} for n, (a, _) in core.CHIP.items()},
           "batch1": {"latency_ms": latency, "fps": 1000 / latency}, "steady_state": {"interval_ms": interval, "fps": 1000 / interval},
           "conventions": {"batch1": "first read address to last write response, memory to memory, network resident", "steady_state": "images of one batch, 40-cycle memory, 64 bits per cycle",
                           "power": "post-route, activity of two steady-state image intervals on the routed netlist; excludes memory, its controller and the processor"}}
    if (source / "power.rpt").is_file():
        names = {"Total On-Chip Power (W)": "total_w", "Dynamic (W)": "dynamic_w", "Device Static (W)": "static_w", "Confidence Level": "confidence", "Design Nets Matched": "nets_matched"}
        found = {names[c[0]]: c[1] for c in core.rows((source / "power.rpt").read_text()) if len(c) > 1 and c[0] in names}
        out["power"] = {k: float(v) if k.endswith("_w") else v for k, v in found.items()}
        for point, time in ((out["batch1"], latency), (out["steady_state"], interval)):
            point["energy_mj"] = out["power"]["total_w"] * time
            point["gops_per_watt"] = 2 * core.MACS / (point["energy_mj"] * 1e-3) / 1e9
    (RESULTS / "results.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["build", "simulate", "synth", "power", "report"])
    parser.add_argument("--build", type=Path, default=ROOT / "build/rtl_v2_axi", help="directory for builds")
    parser.add_argument("--only", default=".", help="regular expression on the case name")
    parser.add_argument("--jobs", type=int, default=2, help="simulations at a time")
    parser.add_argument("--from", dest="first", choices=["synth", "opt", "place", "route"], default="synth")
    args = parser.parse_args()
    build = args.build.resolve()
    if args.command == "report":
        report()
        return
    core.check_vivado()
    if args.command == "build":
        build_simulation(build)
    elif args.command == "simulate":
        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(lambda name: simulate_case(build, name), [n for n in CASES if re.search(args.only, n)]))
    elif args.command == "synth":
        implement(build, args.first)
    else:
        power(build)


if __name__ == "__main__":
    main()
