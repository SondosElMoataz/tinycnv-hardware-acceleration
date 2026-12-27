"""Comparison table of the GPU, the RTL designs and every implemented FINN design from the retained results: results/comparison.md.

    python -m analysis.benchmark_table

Formulas of the course table: energy = power x latency everywhere; FPS is measured on the GPU and 1000 / latency for the RTL. Steady state, kept
apart: FPS is measured (GPU) or 1 / interval (RTL) and energy = power / FPS.
"""

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPS = 2 * 2_867_840  # per image
BASELINE_PIXEL_WRITES = 3072  # one byte per cycle, before start_i (rtl/tb/tb_tinycnv_top.sv)


def operating_point(power_w, latency_ms):
    energy = power_w * latency_ms
    return {"latency_ms": latency_ms, "fps": 1000 / latency_ms, "energy_mj": energy, "gops_per_watt": OPS / (energy * 1e-3) / 1e9}


def steady_state(power_w, fps):
    point = operating_point(power_w, 1000 / fps)
    return {"interval_ms": point.pop("latency_ms"), **point}


def load(path):
    return json.loads((ROOT / path).read_text())


def gpu(run):
    power = run["power"]["mean_w"]
    return {"precision": run["model"].upper() + (" simulated" if run["model"] == "w4a4" else ""), "accuracy": run["accuracy"], "clock": "1,590 MHz boost", "power": power,
            "batch1": operating_point(power, run["latency_ms_per_image"]["mean"]), "steady": steady_state(power, run["throughput_fps"]["mean"]),
            "window_energy_mj": run["energy_mj_per_image"], "logic": f"{run['memory']['max_allocated_mib']:.0f} MiB VRAM", "memory": f"{run['power']['gpu_utilization_percent_mean']:.0f}% GPU busy"}


def finn(result):
    """Column of one results/finn/<config>/results.json; FINN counts latency from the first input to the last output of a single image."""
    routed, sim = result["post_implementation"], result["simulation"]
    period, power, use = routed["timing"]["period_ns"] * 1e-6, routed["power"]["total_w"], routed["utilization"]
    return {"precision": "W4A4", "accuracy": result["functional"]["accuracy"], "clock": f"{1e-3 / period:.0f} MHz (Fmax {result['derived']['fmax_estimate_mhz']:.0f})", "power": power,
            "batch1": operating_point(power, sim["latency_cycles"] * period), "steady": steady_state(power, 1000 / (sim["interval_cycles"] * period)),
            "logic": f"{use['luts']['percent']:.1f}% / {use['ffs']['percent']:.1f}%", "memory": f"{use['bram_tiles']['percent']:.1f}% / {use['dsps']['percent']:.1f}%"}


def finn_columns(directory):
    """Only designs that are routed and have SAIF power; estimates never enter the table."""
    found = [json.loads(path.read_text()) for path in sorted(directory.glob("*/results.json"))]
    return {f"FINN {r['config']}": finn(r) for r in found if (r.get("post_implementation") or {}).get("power")}


def columns():
    out = {f"GPU {r['model'].upper()}, batch {r['batch_size']}": gpu(r) for r in load("results/gpu/nvml/results.json")["runs"]}
    accuracy = load("results/seed42-v1/integer-test.json")["integer_accuracy"]

    base = load("results/rtl/gating0/results.json")
    period, power, use = base["implementation"]["period_ns"] * 1e-6, base["power"]["total_w"], base["utilization"]
    compute = base["cycles_per_image"]["mean"]
    first = BASELINE_PIXEL_WRITES + 1 + compute  # one cycle for start_i
    out["Baseline RTL"] = {
        "precision": "W4A4", "accuracy": accuracy, "clock": f"{base['clock_mhz']:.0f} MHz (Fmax {base['fmax_estimate_mhz']:.0f})", "power": power,
        "batch1": operating_point(power, first * period), "last_pixel_ms": (first - BASELINE_PIXEL_WRITES + 1) * period, "compute_ms": compute * period,
        "steady": steady_state(power, 1 / ((first + 1) * period) * 1000),  # the next image loads only after done_o
        "logic": f"{use['luts']['percent']:.1f}% / {use['ffs']['percent']:.1f}%", "memory": f"{use['bram_tiles']['percent']:.1f}% / {use['dsps']['percent']:.1f}%"}

    v2 = load("results/rtl_v2/4ns/results.json")
    period_ns, sim, power, use = float(v2["implementation"]["period_ns"]), load("results/rtl_v2/simulation.json"), v2["power"]["total_w"], v2["utilization"]
    period = period_ns * 1e-6
    out["RTL V2"] = {
        "precision": "W4A4, DSP packing", "accuracy": accuracy, "clock": f"{v2['clock_mhz']:.0f} MHz (Fmax {1000 / (period_ns - float(v2['implementation']['wns_ns'])):.0f})", "power": power,
        "batch1": operating_point(power, sim["first_pixel_to_logits_cycles"] * period), "last_pixel_ms": sim["last_pixel_to_logits_cycles"] * period,
        "compute_ms": sim["compute_cycles"] * period, "steady": steady_state(power, 1000 / (sim["interval_cycles"] * period)),
        "logic": f"{use['CLB LUTs']['percent']:.1f}% / {use['CLB Registers']['percent']:.1f}%", "memory": f"{use['Block RAM Tile']['percent']:.1f}% / {use['DSPs']['percent']:.1f}%"}
    return {**out, **finn_columns(ROOT / "results/finn")}


def memory_interface():
    """RTL V2 as a core and with its AXI DMA. The batch-1 latencies have different boundaries, so they stay out of the course table."""
    core, core_sim = load("results/rtl_v2/4ns/results.json"), load("results/rtl_v2/simulation.json")
    full, cases = load("results/rtl_v2_axi/results.json"), load("results/rtl_v2_axi/simulation.json")["cases"]
    period = float(full["implementation"]["period_ns"]) * 1e-6
    names, data = ["Core only", "With memory interface"], {}
    for name, result, interval in zip(names, (core, full), (core_sim["interval_cycles"], cases["baseline"]["interval"]), strict=True):
        timing, use, power = result["implementation"], result["utilization"], result["power"]
        data[name] = {"slack": f"{float(timing['wns_ns']):+.3f} / {float(timing['whs_ns']):+.3f}", "logic": f"{use['CLB LUTs']['used']:,.0f} / {use['CLB Registers']['used']:,.0f}",
                      "memory": f"{use['Block RAM Tile']['used']:g} / {use['DSPs']['used']:,.0f}", "interval": f"{interval:,}", "fps": number(1 / (interval * period) * 1000),
                      "power": f"{power['total_w']:.3f} / {power['dynamic_w']:.3f}", "energy": f"{power['total_w'] * interval * period:.4f}"}
    rows = [("Setup / hold slack at 4 ns, ns", "slack"), ("LUT / FF", "logic"), ("BRAM36 / DSP", "memory"), ("Cycles between images", "interval"), ("Throughput, FPS", "fps"),
            ("Power, total / dynamic, W", "power"), ("Energy, mJ = power / FPS", "energy")]
    movement = [("Network resident, loading overlaps computation", "baseline"), ("No overlap: next image requested after the previous result", "no_overlap"),
                ("Network loaded again before every image", "reload_network"), ("Half the memory bandwidth (1 GB/s)", "rate_50"), ("A quarter of the bandwidth (0.5 GB/s)", "rate_25"),
                ("Memory latency 400 cycles", "latency_400"), ("Memory latency 800 cycles", "latency_800")]
    return [*grid(names, data, [(label, lambda c, k=key: c[k]) for label, key in rows]),
            "| Data movement, simulated | Cycles between images | FPS |", "| --- | ---: | ---: |",
            *(f"| {label} | {cases[key]['interval']:,} | {number(1 / (cases[key]['interval'] * period) * 1000)} |" for label, key in movement), "",
            (f"Batch 1 takes {cases['batch1']['total'] * period:.5f} ms from the first read address to the last write response, against {core_sim['first_pixel_to_logits_cycles'] * period:.5f} ms from the first "
             "pixel to the logits of the core. The memory is a simulation model; power excludes it, its controller and the processor."), ""]


def packing_ablation():
    """One block of four PEs routed with four products and with one product per DSP; block-level figures, not an accelerator."""
    runs = {row["run"]: row for row in csv.DictReader((ROOT / "results/synthesis/results.csv").open())}
    data = {}
    for name, run in (("Packing on", "P_packing_on"), ("Packing off", "P_packing_off")):
        source = ROOT / "results/synthesis" / run
        facts = dict(line.split(maxsplit=1) for line in (source / "facts.txt").read_text().splitlines())
        dsp_power = next(line.split("|")[2].strip() for line in (source / "power.rpt").read_text().splitlines() if line.startswith("| DSPs "))
        data[name] = {"multipliers": runs[run]["multipliers"], "dsp": facts["dsp"], "logic": f"{int(facts['lut']):,} / {int(facts['ff']):,}",
                      "slack": f"{float(facts['wns_ns']):+.3f} / {float(facts['whs_ns']):+.3f}", "power": f"{runs[run]['dynamic_w']} / {dsp_power}"}
    rows = [("Multipliers", "multipliers"), ("DSP48E2", "dsp"), ("LUT / FF", "logic"), ("Setup / hold slack at 4 ns, ns", "slack"), ("Dynamic power, block / its DSPs, W", "power")]
    return grid(list(data), data, [(label, lambda c, k=key: c[k]) for label, key in rows])


def number(value):
    return f"{value:,.0f}" if value >= 1000 else f"{value:.3g}"


def grid(names, data, rows):
    lines = ["| Metric | " + " | ".join(names) + " |", "| --- |" + " ---: |" * len(names)]
    return [*lines, *("| " + " | ".join([label, *(cell(data[n]) for n in names)]) + " |" for label, cell in rows), ""]


def render():
    data = columns()
    single = [n for n in data if "batch 64" not in n]
    b64 = [n for n in data if "batch 64" in n]
    rtl = ["Baseline RTL", "RTL V2"]
    status = "" if any(n.startswith("FINN") for n in data) else " FINN is pending: no hardware has been built."
    point = [("Latency, ms per image", lambda c: number(c["batch1"]["latency_ms"])), ("Throughput, FPS (GPU measured; RTL 1000 / latency; FINN pipeline interval)", lambda c: number(c["batch1" if "compute_ms" in c else "steady"]["fps"])),
             ("Power, W", lambda c: number(c["power"])), ("Energy, mJ = power x latency", lambda c: number(c["batch1"]["energy_mj"])),
             ("GOPS/W", lambda c: number(c["batch1"]["gops_per_watt"]))]
    steady = [("Interval, ms per image", lambda c: number(c["steady"]["interval_ms"])), ("Throughput, FPS", lambda c: number(c["steady"]["fps"])),
              ("Energy, mJ = power / FPS", lambda c: number(c["steady"]["energy_mj"])), ("GOPS/W", lambda c: number(c["steady"]["gops_per_watt"]))]
    size = [("Precision", lambda c: c["precision"]), ("Top-1 accuracy", lambda c: f"{100 * c['accuracy']:.2f}%"), ("Clock", lambda c: c["clock"])]
    use = [("LUT / FF, or VRAM", lambda c: c["logic"]), ("BRAM / DSP, or GPU busy", lambda c: c["memory"])]
    return "\n".join([
        "# GPU, RTL and FINN comparison", "", f"Generated by `python -m analysis.benchmark_table` from the retained results.{status}", "",
        "## Course table: batch 1", "", "RTL latency runs from the first pixel to the logits, starting idle.", "", *grid(single, data, [*size, *point, *use]),
        "## GPU at batch 64", "", *grid(b64, data, [*size[1:2], *point, *use]),
        "## Steady state", "", "Images follow each other without a pause. Not the batch-1 figures of the course table.", "", *grid(list(data), data, steady),
        "## RTL latency by definition", "",
        *grid(rtl, data, [("First pixel to logits, ms", lambda c: number(c["batch1"]["latency_ms"])), ("Last pixel to logits, ms", lambda c: number(c["last_pixel_ms"])),
                          ("Start of computation to logits, ms", lambda c: number(c["compute_ms"])), ("Between images, ms", lambda c: number(c["steady"]["interval_ms"]))]),
        "## RTL V2 with its memory interface", "", "The tables above use the core alone. This one adds the AXI DMA path to external memory; both designs are routed separately.", "", *memory_interface(),
        "## DSP packing ablation", "", ("One block of four PEs with the parameters of RTL V2, post-route. Power, energy and slack of the block must not be scaled to an accelerator; "
                                        "only the DSP count carries over: 4,608 multipliers with one DSP each would not fit the 2,520 of the chip."), "", *packing_ablation(),
        "## Basis of the figures", "",
        "- **Timing boundary.** GPU images are already in GPU memory, so its latency has no input transfer. The closest RTL figure is last pixel to logits.",
        "- **GPU throughput** covers complete passes over the test set, gaps between batches included, so it is below 1000 / latency.",
        "- **Baseline cycles.** Start to done is simulated (80,974). First pixel, last pixel and interval are derived: the bench writes 3,072 pixels, one per cycle, then pulses start.",
        "- **RTL V2 cycles.** All four are simulated. 512 input words enter at one per cycle; the next image loads during computation, so the interval is shorter than the latency.",
        "- **RTL V2 power** was recorded while streaming. Batch-1 energy multiplies it by the latency of a single image, as the course table defines, and probably overstates it.",
        "- **Baseline power** covers one image and the initial loading of weights and thresholds, about 14% of the recorded cycles.",
        *(["- **FINN cycles** come from RTL simulation of the generated design. Latency runs from the first pixel to the last logit; throughput is one image per interval.",
           "- **FINN power** was recorded over two whole images while streaming, like RTL V2, and multiplied by the latency for batch 1.",
           "- **FINN v2_throughput_optimized** holds the corrected implementation; the failed first one is in `results/finn/v2_throughput_optimized_failed`."]
          if "FINN v2_throughput_optimized" in data else []),
        "- **GPU energy.** The benchmark's own figure divides the energy of the whole measurement window, gaps between batches included, by the images: "
        + ", ".join(f"{number(c['window_energy_mj'])} mJ ({n[4:]})" for n, c in data.items() if n.startswith("GPU")) + ".",
        "- **Power boundary.** GPU: board power with memory and cooling. RTL: chip power of an out-of-context design without processor system, AXI or I/O.",
        "- **GPU busy** is the share of time in which a kernel ran (NVML). Occupancy of the SMs was not measured.",
        "- **Accuracy of the RTL** is that of the integer reference on 10,000 images; the RTL matches it bit for bit on 16.",
    ]) + "\n"


if __name__ == "__main__":
    (ROOT / "results/comparison.md").write_text(render())
    print(render())
