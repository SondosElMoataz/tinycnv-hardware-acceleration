<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "search of documentation and download it in docs and write small md file in docs (just bullet points of numbers of chip specs like num of dsps, bram etc..." -->
# ZU9EG chip specs

Part used in this project: `xczu9eg-ffvb1156-2-e` (speed grade -2, VCCINT 0.85 V).
Machine-readable copy for the experiments: [configs/zu9eg.yaml](../../configs/zu9eg.yaml).

**Logic** (DS891)
- CLBs: 34,260 (= LUTs / 8; each CLB has 8 LUTs and 16 flip-flops)
- LUTs: 274,080
- Flip-flops: 548,160
- LUTs usable as memory (SLICEM): 144,000 (Vivado utilization report)

**Compute** (DS891)
- DSP slices: 2,520, each with a 27 x 18 multiplier and 48-bit accumulator

**On-chip memory** (DS891, UG573, UG574)
- Block RAM: 912 x 36 Kb = 32.1 Mb; each splits into two 18 Kb RAMs
- Widest BRAM36 shape: 512 x 72 bit, 1 read + 1 write port (simple dual-port)
- UltraRAM: none
- Distributed RAM: 8.8 Mb; one SLICEM (8 LUTs) holds 32 x 14 bit or 64 x 7 bit (simple dual-port)
- PS on-chip memory (OCM): 256 KB

**External memory** (DS891, DS925)
- PS DDR4: 64-bit, up to 2400 Mb/s per pin = 19.2 GB/s peak
- PL to PS DDR: 4 HP AXI ports (+ 2 coherent HPC), up to 128 bit each

**Maximum clocks at -2, 0.85 V** (DS925; upper limits, not what a design will reach)
- Block RAM: 738 MHz (637 MHz in READ_FIRST mode)
- DSP: 775 MHz fully pipelined
- Global clock: 775 MHz
- PS-PL AXI: 333 MHz

**Sources** (AMD, downloaded 2026-12-25)
- [DS891](ds891.pdf) v1.11.1, overview: <https://docs.amd.com/v/u/en-US/ds891-zynq-ultrascale-plus-overview>
- [DS925](ds925.pdf) v1.30, DC and AC characteristics: <https://docs.amd.com/r/en-US/ds925-zynq-ultrascale-plus>
- [UG573](ug573.pdf) v1.14, memory resources
- [UG574](ug574.pdf) v1.6, configurable logic block
