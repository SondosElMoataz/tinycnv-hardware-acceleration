<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "let's start with baseline with just small readme and where are files and make other expirments follow same" -->
# 00: Baseline 8x8

**Question:** how does a generic 8x8 (64 PE) output-stationary W4A4 array run TinyCNV?

**Setup:** generic memories, not yet shaped to the FPGA: 16 KiB GLB, 64-bit ports, 8- and 16-entry register files.

**Files** (kept in their original folders)

| What | Where |
| --- | --- |
| Timeloop architecture, energy table | [timeloop/arch/](../../timeloop/arch/) (`tinycnv.yaml`, `ert.yaml`) |
| Constraints, mappings | [timeloop/constraints/](../../timeloop/constraints/), [timeloop/mappings/](../../timeloop/mappings/) |
| Timeloop results | [results/timeloop/summary.md](../../results/timeloop/summary.md) |
| Same hardware, larger search (`ref`) | [arch_sweep/summary.md](../../results/timeloop/experiments/arch_sweep/summary.md) |
| RTL, testbenches, Vivado scripts | [rtl/](../../rtl/README.md) |
| RTL and Vivado results | [results/rtl/](../../results/rtl/) (`gating0`, `gating1`) |

**Result**

| Metric | Value |
| --- | ---: |
| Timeloop cycles, `ref` (8-bit Conv1, FC on both axes) | 55,104 |
| RTL cycles per image | 80,974 |
| Latency at 100 MHz | 0.810 ms |
| LUT / FF / BRAM36 / DSP (no gating) | 10,679 / 9,474 / 15.5 / 0 |
| On-chip power (no gating) | 0.723 W |
