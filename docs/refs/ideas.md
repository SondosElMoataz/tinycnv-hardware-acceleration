<!-- AI-written: Claude (research agent spawned by Claude Opus 5.5). Prompt: "search on internet on recent researchs (add in docs/refs) if you find inspirations ... research agent to serch for new research ideas to maximize performance" -->

# Architecture-level experiment ideas for TinyCNV (ranked)

Paper details and links are in [README.md](README.md).

## Numbers used

| Layer | Shape (K, C, R=S, P=Q) | MACs/image |
|---|---|---|
| Conv1 | 16, 3 (x2 nibble passes), 3, 32 | 884,736 |
| Conv2 | 32, 16, 3, 16 | 1,179,648 |
| Conv3 | 64, 32, 3, 8 | 1,179,648 |
| FC1 | 64, 1024, -, - | 65,536 |
| FC2 | 10, 64, -, - | 640 |
| **Sum** | | **3,310,208** |


**Baseline:** one RS 48x32 array (1,536 PEs) running the layers one after another:

- Conv1: 3,072 cycles
- Conv2: 768 cycles
- Conv3: 768 cycles
- Total: about 4,608 cycles plus FC, which is about 21.7k images/s at 100 MHz.

The OS 32x32 array takes 4,032 cycles.

**Two words used below:**

- **Interval:** cycles between two finished images. Throughput = clock / interval.
- **Latency:** cycles for one image from start to end.

---

## 1. Fix Conv1 mapping on the existing array (cheapest win)

**Idea.** Conv1 has only 3 input channels, so the RS rows (C x R = 9) leave 39 of 48 rows idle. There are two fixes:

- Treat the two nibble passes as 2 extra "channels" (C = 6, so 18 rows).
- Let the output width Q (or P) be spread across the array too, so the array is filled with pixels instead of channels.

**From.** Eyeriss v2 and MAERI (flexible mapping for layers with few channels), Ma et al. FPGA 2017 (pick unroll factors that divide the layer).

**Gain.** At full use, Conv1 takes 884,736 / 1,536 = 576 cycles instead of 3,072. The total becomes 576 + 768 + 768 = 2,112 cycles, about **2.2x throughput and lower latency**.

**Timeloop recipe.**

- Problem for Conv1: either C = 6 (nibble passes as channels), or keep C = 3 and add the nibble pass as an extra loop that the mapper may unroll spatially.
- Mapper constraints: allow `Q` (and `P`) in the spatial factors of the PE level for Conv1 only, for example X: `Q K`, Y: `C R S`.
- Keep the arch file unchanged. This is a new config inside the experiment, because the baseline stays.

## 2. Pack 2 or 4 4-bit MACs per DSP48E2 (more PEs for the same DSPs)

**Idea.** A DSP48E2 has a 27x18 multiplier. With 4-bit numbers, several products fit in one multiply if they share one input. For example, one activation times 2 or 4 different weights gives 2 or 4 MACs per DSP.

**From.**

- WP486: 2 INT8 MACs per DSP.
- WP521 and Sommer et al. FPL 2022: 4 exact INT4 multiplies per DSP, 6 with small errors.
- Li et al. FPL 2024.

**Gain.**

| Option | MAC units (2,520 DSPs) | Ideal interval for 3.31 M MACs | Images/s at 100 MHz |
|---|---|---|---|
| Today, using 1,536 | 1,536 | ~2,155 cycles | |
| 2x packing | 5,040 | 657 cycles | |
| 4x packing | 10,080 | 328 cycles | about 305k (about 14x baseline) |

The catch is layer size. K x C x R x S is only 864 for Conv1 (with C = 6), 4,608 for Conv2 and 18,432 for Conv3. Above about 864 PEs, Conv1 must spread pixels (P/Q) across the array, as in idea 1.

**Timeloop recipe.**

- Add an inner spatial level `DSP` of size `pack` (2 or 4) under each PE. Mapper constraint at that level: spatial factor `K = pack` (weights differ, activation is shared). This is the real packing rule.
- Set the total MAC instances to DSPs x pack, for example 48x32x4. Sweep pack in {1, 2, 4}.
- Keep MAC energy per instance the same, or scale it by 1/pack in Accelergy.

## 3. Layer-pipelined heterogeneous arrays: one array per layer (FINN style)

**Idea.** Today one array runs Conv1, then Conv2, then Conv3. Instead, build 4 smaller arrays, one per layer (FC2 can share with FC1), all working at the same time on different images. Size each array by its layer's MAC count so all stages take about the same time. Each stage can also use its own best dataflow (Herald): OS or pixel-parallel for Conv1, RS for Conv2/3, WS for FC1.

**From.** Shen et al. ISCA 2017 (multi-CLP), FINN / FINN-R (folding), DNNBuilder, TGPA, Herald, SET (Cai et al. ISCA 2023), DNNExplorer (hybrid).

**Gain.** With the same 1,536 PEs, split as Conv1 432 (16x27), Conv2 512 (32x16), Conv3 512 (64x8), FC1 64:

| Stage | PEs | Cycles |
|---|---|---|
| Conv1 | 432 | 2,048 |
| Conv2 | 512 | 2,304 |
| Conv3 | 512 | 2,304 |
| FC1 | 64 | 1,024 |

- Interval = max = 2,304 cycles, so **2x throughput** over 4,608.
- Frame-level latency = sum = 7,680 cycles, which is worse. Idea 4 fixes this.
- Combined with 4x packing (10,080 MACs), the balanced interval is about 328 cycles.

**Timeloop recipe.**

- One arch YAML per stage (own meshX/meshY, own buffers), each run on its own layer.
- Small Python step on the per-layer `cycles`:
  - interval = max(stage cycles)
  - latency = sum(stage cycles)
  - PEs = sum(stage PEs), and it must stay within the budget
- Sweep the PE split, for example a grid over ratios, and pick the minimum interval under the DSP budget.
- Also check BRAM: each stage holds its own weights (Petrica et al. FPT 2020).

## 4. Tile-grained or fused pipelining for latency (row pipelining)

**Idea.** In idea 3, a stage waits for the full feature map from the stage before it. Instead, Conv2 can start as soon as the first few rows of Conv1 (after pooling) are ready, like a line buffer. All stages then overlap on the same image.

**From.** Alwani MICRO 2016 (fused layers), TGPA, DNNBuilder, Stream (ISPASS 2023), DeFiNES, LoopTree, TileFlow.

**Gain.** In the idea-3 split, Conv1 produces 32 output rows in 2,048 cycles, so 64 cycles per row. Conv2 needs about 6 Conv1 rows (3 rows after the 2x2 pool) before it can start, and so on. Latency becomes about max stage + small fills, roughly 2,304 + ~500, so **about 2.8k cycles instead of 7.7k**. The interval stays the same.

**Timeloop recipe.**

- Run Timeloop per layer with the problem cut to a row tile (for example P = 2 output rows) to get cycles per row tile.
- Analytic model:
  - latency = sum over stages of (rows needed before the next stage can start x cycles per row) + the slowest stage's full time
  - interval unchanged
- Optional cross-check with Stream or LoopTree. Both are open-source and built for exactly this.

## 5. Bank the FC1 weights in parallel BRAMs

**Idea.** FC1 uses each weight once per image, so its speed is set by how many weights per cycle the buffer can deliver, not by PEs.

**From.** Escher (FCCM 2017), Zhang FPGA 2015 (roofline), Petrica FPT 2020.

**Gain.**

- FC1 cycles ≥ 65,536 / (weights per cycle).
- The 32 KiB of 4-bit weights already needs 8 BRAM36. One BRAM36 port at its widest (72 bits) gives 18 weights/cycle. That is 8 x 18 = 144 weights/cycle with one port, or 288 with both ports, so 455 or 228 cycles.
- That is below the 2,304-cycle interval of idea 3, but it matters once packing brings the interval near 328.
- Batch B divides weight reads per image by B.

**Timeloop recipe.**

- Give the weight buffer level of FC1 `instances = n_banks` (or raise `read_bandwidth` to n_banks x 18 words/cycle).
- Sweep n_banks in {1, 2, 4, 8, 16} and batch N in {1, 4, 16}.

## 6. Scale-out: several small arrays, each on its own image

**Idea.** Instead of one 48x32 array, use for example 4 arrays of 24x16, each running a full image. Small arrays waste fewer PEs on small layers (Conv1, Conv3 with P = 8, FC). Throughput scales with the number of copies, and latency is that of one small array.

**From.** SCALE-Sim scale-up versus scale-out (ISPASS 2020), TANGRAM.

**Gain.** This only helps if utilization drops on big arrays. With idea 1 applied, the 1,536-PE array is near full use, so the gain is mainly for the packed case (5k to 10k PEs), where one array cannot be filled by Conv1/Conv3.

**Timeloop recipe.**

- Problem: set `N = copies` (batch).
- Arch: add a top spatial level of size `copies` with constraint spatial `N = copies`, and run with weights shared or multicast.
- Equivalent check: run a single small array and multiply throughput by copies.

## 7. Clock-rate parameter

**Idea.** Cycles do not change with the clock, but images/s does. AMD's own ZU+ DPU runs its DSP array at 650 MHz (2x the 325 MHz data clock).

**From.** PG338, Zhang ISCAS 2019, AutoSA.

**Gain.** At 300 MHz, any design above is 3x more images/s. A double-pumped DSP clock is the same as another 2x pack factor in idea 2.

**Timeloop recipe.** Nothing in Timeloop. Only report images/s = f / interval for f in {100, 200, 300} MHz. This is partly a physical question, so treat it as a sensitivity row, not a main result.

## 8. LUT-based or bit-serial extra MACs (beyond the DSP budget)

**Idea.** 4x4-bit multiplies are small enough to build in LUTs. A second compute array made of LUT MACs, or a bit-serial array, can add PEs on top of the 2,520 DSPs. For example, give Conv1 or FC1 their own LUT array.

**From.** LUTNet, LogicNets, BISMO, Stripes, Loom, Bit Fusion (2-bit units composed into 4/8-bit, which matches our 8-bit Conv1 input done as two nibble passes).

**Gain.** It depends on how many LUTs one 4-bit MAC costs. Measure it once in Vivado; I did not find a reliable figure to quote. Then extra PEs = spare LUTs / LUTs per MAC.

**Timeloop recipe.**

- Add the extra PEs to the stage that is the bottleneck in idea 3.
- For bit-serial, model a PE as 1 MAC per 4 cycles (or per `bits` cycles) by scaling its count by 1/4.

---

## Suggested order

1. Idea 1, then combined with idea 2 (pack in {1, 2, 4}).
2. Idea 3 using the per-layer best results.
3. Analytic ideas 4 and 5 on top.

Ideas 6 to 8 are sensitivity sweeps.
