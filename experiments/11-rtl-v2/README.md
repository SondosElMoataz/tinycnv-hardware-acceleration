<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "for 11 I want you to pull branch rtl-v2-accelerator dont let documents change just the last 4 commits where files changed (FINN, RTL, etc...) and run it in Vivado (dont copy files just change it in expr11/README.md and write results inside expr11)" -->
# 11 — RTL V2 accelerator (branch `rtl-v2-accelerator`) in Vivado

The branch's code is used where it lives; nothing is copied into this folder.

## What was taken from the branch

The files added or changed by its 4 commits (82f81e7, 996cb0a, 7c0c7e9, a05d710), checked out with
`git checkout origin/rtl-v2-accelerator -- <files>`, **without** documents (`*.md`, `docs/`), the branch's results
(`results/`) and tests (`tests/`, `finn/tests/`): 789 files.

| Path | What |
|---|---|
| `rtl_v2/` | the 16x8x36 accelerator (16x8 PEs, 36 W4A4 multipliers each, 1,152 DSPs), generator, Vivado flow |
| `experiments/synthesis/` | DSP cells, accumulators, loop nest, weight store used by `rtl_v2/` |
| `optional/rtl_v2_lowmem/` | the same Vivado flow split into stages, for 16 GB machines |
| `finn/` | FINN flow and foldings matched to RTL V2 |
| `timeloop/arch, constraints, prob, mapper, scripts, *.toml` | the branch's design-space exploration |
| `analysis/benchmark_table.py` | benchmark table |
| `.gitignore`, `timeloop/scripts/run.sh` | the only existing files changed |

`results/rtl_v2` and `results/rtl_v2_lowmem` are links to `results/` here, so the branch's scripts write into this folder unchanged.

## Run

```bash
bash experiments/11-rtl-v2/run.sh
```

Verilator simulation of 16 golden images, then synthesis, placement and routing at 4 ns (250 MHz) with the
low-memory flow, then power from the routed netlist on real images.

## Results

Run on 2026-12-26, Vivado 2026.2, low-memory flow (2 threads), 4 ns. Full numbers in
[results/rtl_v2/4ns/results.json](results/rtl_v2/4ns/results.json), log in `results/run.log`.

| | Value |
|---|---|
| Verilator | 16 images, 459,936 sums and 160 logits match; pauses and 7 reset points pass |
| Timing at 250 MHz | setup +0.107 ns, hold +0.019 ns, 0 routing errors |
| Cycles between images / first pixel to logits | 1,078 / 1,584 |
| Layer cycles (Conv1/2/3/FC1/FC2) | 298 / 298 / 298 / 102 / 31 |
| Steady-state throughput | **231,911 images/s** |
| Batch-1 latency | 6.34 µs (157,828 images/s) |
| LUT / FF / BRAM36 / DSP | 32,966 (12 %) / 28,765 (5 %) / 72 (8 %) / 1,152 (46 %) |
| Power total / dynamic (routed netlist, real images, 99 % nets matched) | 3.19 W / 2.56 W |
| Energy per image, steady state | 13.8 µJ (417 GOPS/W) |

Every number matches the branch's own results: the run reproduces them on this machine.

## Compared with experiments 08 and 09 (Timeloop and synthesis estimates, 100 MHz)

| | Images/s | Clock | DSP | LUT | Evidence |
|---|---|---|---|---|---|
| RTL V2 (this run) | 232k | 250 MHz | 1,152 | 33k | post-route + power |
| Exp 08, DSP layer pipeline | 260k | 100 MHz | 2,368 | ~92k | Timeloop + LUT model |
| Exp 09, DSP + weights-wired LUT layers | 781k | 100 MHz | 2,496 | ~183k | Timeloop + synthesis |

RTL V2 runs all layers on one array in turn (1,078 cycles per image); experiments 08–09 pipeline the layers
with an array per layer, but only at 100 MHz and without placement and routing.
