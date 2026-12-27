# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes start new experiment with AXI DMA, FIFO ... make sure AXI DMA and fifo simulated as same as chip"
"""Experiment 12's pipeline behind an AXI DMA and AXIS FIFOs, with the Zynq PS and its DDR.

    uv run --locked --extra cpu python experiments/14-memory-interface/run.py experiments/14-memory-interface/config.yaml generate sim
    source ~/tools/Xilinx/2026.2/Vivado/settings64.sh first (sim and implement)

bd:        the block design alone (built, validated, generated), to check the IP settings; results/bd.txt.
generate:  DDR image file (HWC bytes as 32-bit little-endian words, the PS VIP's format; .bin for a board) and the
           expected logits.
sim:       Vivado project with the block design, xsim of tb/tb_system.sv with experiment 12's routed pipeline netlist;
           results/sim.txt.
implement: the whole chip placed and routed, pipeline stages from experiment 12's checkpoints, bitstream and
           system.xsa (platform for sw/main.c); results/.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import yaml

cfg = yaml.safe_load(Path(sys.argv[1]).read_text())
here = Path(__file__).parent.resolve()
build, results, hw, exp12 = (Path(cfg[k]).resolve() for k in ("build", "output", "hw", "exp12_build"))


def generate():
    build.mkdir(parents=True, exist_ok=True)
    words, logits, raw = [], [], bytearray()
    for n in range(cfg["images"]):
        chw = [int(x, 16) for x in (hw / f"{n}_pixels.hex").read_text().split()]
        hwc = [chw[c * 1024 + p] for p in range(1024) for c in range(3)]
        raw += bytes(hwc)
        words += [f"{hwc[i] | hwc[i + 1] << 8 | hwc[i + 2] << 16 | hwc[i + 3] << 24:08x}\n" for i in range(0, 3072, 4)]
        lines = (hw / f"{n}_expected.hex").read_text().split()[28736:28746]
        logits.append(f"{sum(((int(v, 16) >> 4) & 0xFFFFFF) << (24 * k) for k, v in enumerate(lines)):060x}\n")
    (build / "ddr_images.hex").write_text("".join(words))
    (build / "ddr_images.bin").write_bytes(raw)                    # the same bytes, for a board (sw/main.c)
    (build / "expected_logits.hex").write_text("".join(logits))


def pipeline_sources():
    units = Path("experiments/synthesis/rtl").resolve()
    rtl12 = Path("experiments/12-pipeline-rtl/rtl").resolve()
    return [exp12 / "net_pkg.sv", rtl12 / "wired_layer.sv", exp12 / "wired_tops.sv",
            *(units / f"{n}.sv" for n in ("sum_tree", "accumulator", "skew", "pe_group")), rtl12 / "pipeline.sv",
            rtl12 / "pipeline_top.sv"]


def vivado(step, work, extra, sources):
    work.mkdir(parents=True, exist_ok=True)
    args = [cfg["clock_mhz"], cfg["dma"]["burst_beats"], cfg["fifo"]["in_depth"], cfg["fifo"]["out_depth"],
            f"0x{cfg['dma']['register_base']:08X}"]
    log = work / "console.log"
    with log.open("w") as handle:
        code = subprocess.run(["vivado", "-mode", "batch", "-nojournal", "-log", work / "vivado.log", "-source",
                               here / "vivado/system.tcl", "-tclargs", step, work, *map(str, args), extra, "--", *sources],
                              stdout=handle, stderr=subprocess.STDOUT, cwd=work).returncode
    text = log.read_text(errors="replace")
    if code:
        sys.exit(f"FAILED: see {log}\n" + "\n".join(l for l in text.splitlines() if "ERROR" in l)[:3000])
    return text


def bd():
    work = build / "bd"
    shutil.rmtree(work, ignore_errors=True)
    text = vivado("bd", work, "-", [])
    lines = [l for l in text.splitlines() if l.startswith(("address", "pl_clk0_mhz", "CRITICAL WARNING", "WARNING: [BD"))]
    print("\n".join(lines), flush=True)
    results.mkdir(parents=True, exist_ok=True)
    (results / "bd.txt").write_text("\n".join(lines) + "\n")


def sim():
    work = build / "sim"
    shutil.rmtree(work, ignore_errors=True)
    ddr = cfg["ddr"]
    plus = " ".join(f"-testplusarg {k}={v}" for k, v in {
        "DDR": build / "ddr_images.hex", "EXPECTED": build / "expected_logits.hex", "IMAGES": cfg["images"],
        "LATENCY": ddr["latency"], "REG": f"{cfg['dma']['register_base']:08x}", "IN": f"{ddr['images_addr']:08x}",
        "OUT": f"{ddr['logits_addr']:08x}"}.items())
    # pipeline: "standin" (tb/pipeline_standin.sv) or "netlist" (exp 12 routed); its RTL and the netlist both grew xelab
    # past the machine's 14 GB with the AMD IP
    pipe = here / "tb/pipeline_standin.sv" if cfg["pipeline_sim"] == "standin" else Path(cfg["pipeline_netlist"]).resolve()
    vivado("sim", work, plus, [here / "rtl/stream_adapter.sv", pipe, here / "tb/tb_system.sv"])
    xsim = work / "project/system.sim/sim_1/behav/xsim"
    for script in ("compile.sh", "elaborate.sh", "simulate.sh"):
        with (xsim / f"{script[:-3]}_console.log").open("w") as handle:
            if subprocess.run(["bash", script], cwd=xsim, stdout=handle, stderr=subprocess.STDOUT).returncode:
                sys.exit(f"FAILED: {xsim / script}, see {xsim / (script[:-3] + '_console.log')}")
    simlog = xsim / "simulate.log"
    keep = ("address", "pl_clk0_mhz", "MM2S", "S2MM", "image", "images", "dma_start", "interval", "HP0", "PASS", "FAIL")
    lines = [l for l in (work / "console.log").read_text(errors="replace").splitlines() if l.startswith(keep[:2])]
    lines += [l for l in simlog.read_text(errors="replace").splitlines() if l.startswith(keep[2:])]
    print("\n".join(lines), flush=True)
    results.mkdir(parents=True, exist_ok=True)
    (results / "sim.txt").write_text("\n".join(lines) + "\n")


def implement():
    work = build / "implement"
    shutil.rmtree(work, ignore_errors=True)
    stages = exp12 / "vivado"
    vivado("implement", work, stages, [here / "rtl/stream_adapter.sv", exp12 / "net_pkg.sv",
                                       Path("experiments/12-pipeline-rtl/rtl/pipeline_top.sv").resolve()])
    results.mkdir(parents=True, exist_ok=True)
    for report in ("facts.txt", "utilization.rpt", "utilization_hierarchy.rpt", "timing_summary.rpt", "critical_paths.rpt",
                   "power_vectorless.rpt"):
        shutil.copy(work / report, results / report)
    print((work / "facts.txt").read_text(), flush=True)


for step in sys.argv[2:]:
    {"bd": bd, "generate": generate, "sim": sim, "implement": implement}[step]()
