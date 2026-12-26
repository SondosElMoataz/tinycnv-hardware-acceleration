<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "I want per output stationary and row stationary I want to explore differint tiling techinches and different PE sizes 8x8 16x16 32x32 so we have 2 (os|rs) x 3 (pe sizes) x 4 tiling sizes" -->
# 02: Dataflow, array size and tiling

**Question:** which dataflow, array size and tile size run the TinyCNV convolutions best on the ZU9EG?

**Setup:** memories and ports from [experiment 01](../01-zu9eg-constraints/), searched over every combination of:

- **Dataflow:** output stationary (OS), row stationary (RS)
- **Array:** 8x8, 16x16, 32x32; for RS also 9x8, 12x16, 12x32, 24x32 and 48x32, whose rows are a multiple of the 3 filter rows; for OS also 16x32
- **Tiling:** output image split into 1, 2, 4 or 8 horizontal strips
- **Layer:** Conv1 (8-bit input as two 4-bit passes), Conv2 and Conv3: 98% of the network's MACs (2,801,664 of 2,867,840)

<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "I dont understand a word in README can you write it so student understand it easier" -->
## Words used below

- **PE** (processing element): one small multiply-add unit. The array is a grid of PEs, e.g. 32x32 = 1,024 PEs.
- **Dataflow:** which numbers stay inside a PE while the others move.
  - **OS** (output stationary): each PE keeps one output pixel and adds into it until it is finished.
  - **RS** (row stationary): each PE keeps one row of a 3x3 filter; a column of PEs adds its rows together.
- **Cycle:** one clock tick. At 100 MHz, 100 cycles = 1 µs.
- **Word:** one 4-bit number (a weight or an activation). Partial sums are 18-bit words.
- **Memories,** from far to near the PEs:
  - **DDR:** the board's main memory, outside the chip.
  - **GLB** (global buffer): on-chip memory that holds one layer's weights and inputs.
  - **AccBuf:** on-chip memory that collects finished output sums.
  - **PsumRF, WeightRF, InputRF:** tiny memories inside each PE.
- **Port / bandwidth:** how many words a memory can read or write per cycle.

## Results

The charts come from `plot.py`. It reads the Timeloop output files directly.
We use the careful searches only. The first quick search stopped too early and gave wrong answers. For example, it
found 18,432 cycles for OS 32x32 on Conv2, where the careful search found 1,152.

### [cycles.png](results/cycles.png): how long each layer takes, for each array size

Each dot is one design. Further right means more PEs; lower means faster.
The dotted line is the best case: every PE works on every cycle.

- **Conv2 and Conv3:** the dots sit on the line. Twice the PEs gives half the time.
- **Conv1:** the dots stop going down. Every RS array from 12x32 to 48x32 needs the same 3,072 cycles.
- **Whole network:** OS 32x32 (1,024 PEs) is the fastest, at 4,032 cycles.
  RS 48x32 has 50% more PEs but is slower (4,608 cycles), because of Conv1.

### [pe_use.png](results/pe_use.png): how many PEs are working

Each bar shows the share of PEs that are doing useful work, then how many PEs that is.
The text after it shows how the work is spread over the rows (Y) and columns (X).
Bar colour: blue = OS, orange = RS. Name colour: green = fastest on that layer, red = slowest.

- **Conv1:** it has only 3 input channels (red, green, blue).
  - With RS, only 3 channels x 3 filter rows = 9 rows can work. On a 48-row array that is 19% of the PEs.
  - With OS on 32x32, Conv1 has only 16 output channels for 32 rows, so half the PEs are idle.
- **Conv2 and Conv3:** almost every design uses 100% of its PEs.

### [bandwidth.png](results/bandwidth.png): how much data each layer moves per cycle

Each bar is what a layer needs, in words per cycle. The black tick is what the memory port can give.
If a bar reaches the tick, that memory slows the PEs down.

- **GLB reads:** OS takes every number straight from the GLB.
  OS 32x32 needs 64 words per cycle, exactly the limit.
- **RS** needs much less from the GLB, but more from DDR: up to 28 of 32 words per cycle on 48x32.
- **AccBuf and DDR writes:** far below their limits.
- The tick also says what the port is in hardware: BRAM36 blocks for GLB and AccBuf, HP AXI ports for DDR.

### [capacity.png](results/capacity.png): how much of each memory a layer fills

Each bar is how many words a layer keeps in that memory. The black tick is the memory's size.

- **GLB:** every layer fits completely. The biggest is Conv3: 25,728 of 32,768 words.
- **AccBuf:** only OS on Conv1 fills it completely. All other cases use a quarter or less.
- **Memories inside the PE:**
  - Conv1 uses all 32 partial-sum slots. Conv2 and Conv3 need 16 or fewer.
  - With OS, the weight and input memories stay empty, because numbers go straight to the multiplier.

## What we learn

1. **No single design is best for every layer.** OS 32x32 is best for Conv1; RS 48x32 is best for Conv2 and Conv3.
   - Option 1: pick a design per layer.
   - Option 2: change how Conv1 is spread over the PEs so it fills them.
2. **OS needs a wide GLB.** A 32x32 OS array reads 64 words (256 bits) per cycle, so the GLB must be split into
   several BRAM blocks that are read at the same time ("banks").
3. **RS needs less GLB but more DDR** as the array grows. Keeping the weights on chip removes this problem
   (experiment 03).
4. **Small memories can be smaller.** The AccBuf port is wider than needed. The PE partial-sum memory needs 32
   slots only for Conv1; 16 are enough for the other layers.

<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "q1. why in cycles conv1 RS cycles doesn't decrease with increasing PEs (write QA section where answer by you in README to document thought process) (write question as is dont change a thing)" and the questions below -->
## Questions and answers

Questions copied as asked; answers checked against the Timeloop files (`results/<pass>/<layer>/<dataflow>/<array>/...`).

**q1. why in cycles conv1 RS cycles doesn't decrease with increasing PEs**

Conv1 can only use 9 rows of an RS array, however many rows the array has.
- In RS, a row of PEs handles one filter row (R) of one input channel (C). Conv1 has 3 filter rows and 3 input
  channels (red, green, blue), so at most 3 x 3 = 9 rows have work.
- The columns hold the output channels and output rows: 16 x 2 = 32 columns, the same on every x32 array.
- So 9 x 32 = 288 PEs work on every RS array from 12x32 to 48x32. Conv1 has 884,736 MACs, and
  884,736 / 288 = 3,072 cycles. The extra rows stay idle.
- Evidence: `rs3/conv1/rs/48x32/1/timeloop-mapper.map.txt`: `C in [0:3) (Spatial-Y)`, `R in [0:3) (Spatial-Y)`,
  `M in [0:16) (Spatial-X)`, `P in [0:2) (Spatial-X)`.
- The two 4-bit halves of each 8-bit input (B = 2) could fill more rows, but our constraints keep them inside the PE.

**q2. I feel like conv2, conv3  we just increasing PE sizes that affect not RS or OS)**

Yes, for time. When every PE is busy, cycles = MACs / PEs, whatever the dataflow.
- For Conv2 and Conv3 almost every design keeps all its PEs busy. The cycles then depend only on the PE count.
- The dataflow still decides three things:
  - **Whether the array can be filled.** RS 32x32 fills only 24 of 32 rows (75%); OS fills only half of 32x32 on Conv1.
  - **How much data moves.** OS 32x32 reads 64 words per cycle from the GLB; RS needs 34 or fewer.
  - **What the PE must contain.** OS keeps partial sums inside the PE; RS adds them down each column.
- So choose the dataflow by memory and hardware cost, and the array size by speed.

**q3 in pe_use how did you get total PEs that can work and I dont understand why RS 9x8 in conv1 is red and OS 32x32 is blue here**

- **Working PEs:** the number of PEs doing a multiply on an average cycle: MACs / cycles. For example,
  884,736 / 1,728 = 512 of 1,024 for OS 32x32 on Conv1.
  - The Y and X text comes from the `(Spatial-Y)` and `(Spatial-X)` loops in `timeloop-mapper.map.txt`.
  - Their product is the same number.
- **Colours:** the chart used two colour codes at once.
  - Bar colour is the dataflow: OS 32x32 is blue because it is OS.
  - Name colour is speed: green = fastest on that layer, red = slowest.
  - RS 9x8 keeps all its PEs busy (100%), but it has only 72 PEs, so it is the slowest on Conv1.
  - OS 32x32 uses only half its PEs, but half of 1,024 is 512, so it is the fastest.
  - A legend line for this is now in the pe_use section above.

**\* are you sure from constrains in bandwidth**

Yes. Both numbers come from Timeloop's `stats.txt`.
- **Built (tick):** the port widths written in the arch files (`timeloop/arch_*.yaml`), repeated in `stats.txt` as
  `Read bandwidth` / `Write bandwidth`:
  - GLB: 64 words, 4 BRAM36 of 64 bits.
  - AccBuf: one partial sum per column (8, 16 or 32).
  - DDR: 32 words, one 128-bit HP port.
- **Needed (bars):** Timeloop's `Read Bandwidth (total)` and `Write Bandwidth (total)`, added up over weights,
  inputs and outputs.
- Example check: OS 32x32 Conv2 reads 32 weight words + 32 input words = 64 per cycle, exactly the 64 built, and
  `Bandwidth throttling : 1.00` (it just fits).
- Two limits of these numbers:
  - They are averages over the whole layer, not peaks.
  - Timeloop assumes data arrives while the PEs compute, so the first load of a layer costs no time.

**\* why in bandwidth there no BRAMs, LUTRAMs I feel like this we need to increas and others need to decrease**

The ticks now also give the port in hardware: GLB and AccBuf in BRAM36 blocks, DDR in HP ports.
- **LUTRAM is not on the chart** because it is the small memory inside each PE (PsumRF, WeightRF, InputRF).
  - Every PE has its own, so no port is shared.
  - A PE reads at most one word from each per cycle, which a LUTRAM can always do.
- **Agreed on the direction:**
  - **GLB read must grow for OS:** OS 32x32 already uses all 4 BRAM36. A larger OS array needs more banks.
  - **AccBuf ports could be narrower:** at most 11 words per cycle are written, which fits in 3 BRAM36 instead of 8.
    But AccBuf's size is set by how much it stores, not by its port: OS on Conv1 fills all 16,384 places.
  - **DDR:** one HP port is enough today. RS 48x32 on Conv3 is closest, at 28 of 32 words.

**q: why in capacity WeightRF and InputRF for conv3 is much larger that conv2**

Conv3 has twice as many output channels as there are columns, so each PE works on 2 filters.
- Example: RS 12x32.
  - **Conv2:** 32 output channels fit the 32 columns, so each PE works on 1 filter. It keeps 3 weights (one filter
    row) x 4 input channels = 12.
  - **Conv3:** 64 output channels on 32 columns, so each PE works on 2 filters: 2 x 12 = 24 weights.
  - **InputRF:** for Conv3 the mapper keeps 4 output columns in the PE, so 6 inputs x 4 channels = 24. For Conv2 it
    keeps 2 output columns, so 4 x 4 = 16.
- Evidence: `rs3/conv2/rs/12x32/1/timeloop-mapper.map.txt` (`WeightRF [ Weights:12 ]`, `InputRF [ Inputs:16 ]`)
  and `rs3/conv3/rs/12x32/1/timeloop-mapper.map.txt` (`WeightRF [ Weights:24 ]`, `InputRF [ Inputs:24 ]`).
- These tile sizes are the mapper's choice; they still fit in the 32 places of each register file.
- Under OS both register files stay empty: weights and inputs go straight from the GLB to the multiplier.
