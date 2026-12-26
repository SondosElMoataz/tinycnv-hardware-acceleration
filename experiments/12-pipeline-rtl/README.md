<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "start building RTL for best combination setup from results 10, 9, 8 ... where do you build it ... yes do it and run vivado on it after you run testbench" -->
# 12 — RTL of the layer pipeline

RTL of experiment 09's best split, built stage by stage, riskiest part first:

| Stage | Hardware (experiment 09) | Buffers (experiment 10) |
|---|---|---|
| Conv1 | 8 weights-wired LUT copies, split by rows | ring of input rows shared by the copies |
| Conv2 | 2 weights-wired LUT copies, split by rows | 10-row ring |
| Conv3 | 3 DSP arrays 48x16, 2×2 packing (experiment 08) | 1 image + 4 rows per array |
| FC1, FC2 | 3 DSP arrays 16x4, batch 2 | 1 image + 4 rows per array |

New code lives here; checked parts of RTL V2 (`rtl_v2/`, `experiments/synthesis/`: packed DSP cells, threshold
unit, pooling) will be used where they are, not copied.

## Step 1 — weights-wired Conv1 and Conv2 copies

`rtl/wired_layer.sv`: one layer copy with the trained weights wired in. Every cycle one input window
(K = C×3×3 codes) in, the M sums of that output position out. Constant products, then a balanced adder tree with
a register on every level, the same depth for every output: latency clog2(K) + 2 cycles.
`run.py vectors` writes a `wired_<layer>` top per layer from `artifacts/seed42-v1/hw/<layer>_weights.mem` and,
from `model/integer_reference.py`, every output position's window and sums for the 16 exported images.

| | Conv1 | Conv2 |
|---|---|---|
| Window K, outputs M, input bits | 27, 16, 8 | 144, 32, 4 |
| MACs per cycle | 432 | 4,608 |
| Positions checked (16 images) | 16,384 | 4,096 |

```bash
uv run --locked --extra cpu python experiments/12-pipeline-rtl/run.py experiments/12-pipeline-rtl/config.yaml vectors sim
source ~/tools/Xilinx/2026.2/Vivado/settings64.sh
uv run --locked --extra cpu python experiments/12-pipeline-rtl/run.py experiments/12-pipeline-rtl/config.yaml vivado
```

### Results (2026-12-26, Vivado 2026.2, out of context, `results/<layer>/`)

| | Conv1 copy | Conv2 copy |
|---|---|---|
| Verilator, back to back and with random gaps | PASS, 262,144 sums bit-exact | PASS, 131,072 sums bit-exact |
| Latency | 7 cycles | 10 cycles |
| Timing at 4 ns (250 MHz): setup / hold slack | **+2.105 / +0.042 ns**, 0 routing errors | **+2.262 / +0.039 ns**, 0 routing errors |
| LUT (post-route) | 5,321 (exp 09 synthesis: 5,344) | 28,342 (exp 09: 28,466) |
| FF | 7,200 | 42,051 |
| DSP | 0 | 0 |
| LUTs per MAC | 12.3 | 6.2 |

- Experiment 09's synthesis LUT counts hold after placement and routing (within 0.5 %).
- Both copies meet 250 MHz with more than 2 ns to spare. Alone they would run near 530–570 MHz; in the full
  chip, routing between blocks will cost some of that.
- The register on every adder level costs FFs (42k for Conv2), not LUTs; the chip has 548k FFs. The 8 Conv1
  and 2 Conv2 copies of the pipeline need about 100k LUTs and 142k FFs.

Step 2 builds the whole network from these copies.

## Step 2 — the whole network as a layer pipeline (`rtl/pipeline.sv`)

One image every **256 cycles**: the 128-cycle split of experiment 09 needs 2,304 DSPs and ~180k LUTs; at 256 cycles
the design uses RTL V2's 1,152 DSPs and fits Vivado on this 16 GB machine. Every stage runs on a fixed schedule:
image n's pixels arrive in cycles 256n .. 256n+255 (4 pixels per cycle, row order) and stage s works on it from
256n + OFF_s.

| Stage | Hardware | Rate | Starts (OFF) |
|---|---|---|---|
| Conv1 | 4 weights-wired copies (`wired_layer`), 64 constant thresholds, 2×2 max | 4 positions / cycle | 10 |
| Conv2 | ring of 4 pooled Conv1 rows; 1 weights-wired copy, 32 thresholds, 2×2 max | 1 position / cycle | 56 |
| Conv3 | two-image buffer; 32 `pe_group`s of `experiments/synthesis` (2×2 packing, 36 DSPs each, 1,152 DSPs); group g = channels 2g, 2g+1 at two neighbouring positions, 4 input channels × 3×3 per cycle | 8 cycles per position pair | 330 |
| FC1 | Conv3's 64 codes of each pooled position, 4 per cycle; 256 LUT MACs, weights in block RAM | 4 inputs / cycle | 370 |
| FC2 | weights-wired (`wired_layer`, 64 inputs, 10 logits) | 1 image / cycle | — |

`run.py pipeline_generate` writes `net_pkg` (all weights; thresholds as constants, `above_<layer>`), the wired tops and the
FC1 ROM from `artifacts/seed42-v1/hw`. Reused unchanged from `experiments/synthesis/rtl/`: `pe_group`, `skew`,
`sum_tree`, `accumulator`.

```bash
uv run --locked --extra cpu python experiments/12-pipeline-rtl/run.py experiments/12-pipeline-rtl/config.yaml pipeline_generate pipeline_sim
source ~/tools/Xilinx/2026.2/Vivado/settings64.sh
uv run --locked --extra cpu python experiments/12-pipeline-rtl/run.py experiments/12-pipeline-rtl/config.yaml pipeline_vivado
```

### Verilator (`results/pipeline/sim.txt`)

16 images back to back: every pooled Conv1 (65,536), Conv2 (32,768) and Conv3 (16,384) code, every FC1 code (1,024)
and all 160 logits match `<i>_outputs.hex` and `<i>_expected.hex`. **PASS**; a new image every 256 cycles, 640 cycles
from an image's first pixel to its logits.

The first run found two spurious Conv3 results right after reset (tag registers power up as image 0); the tag
pipelines now start as frame 255.

### Vivado (`results/pipeline/`, xczu9eg-ffvb1156-2-e, out of context, 4 ns)

Vivado ran out of the machine's memory on the whole design at once, so `vivado/stage.tcl` works bottom-up: each stage
is synthesized alone, the top is synthesized with the stages as black boxes, the stage checkpoints are loaded, and
the whole design is placed and routed. Peak memory was 7.9 GB; it took about 1.6 h.

| | Post-route | ZU9EG |
|---|---|---|
| Setup slack (WNS) | **+0.022 ns** (met) | |
| Hold slack (WHS) | +0.039 ns (met) | |
| Routing errors | 0 | |
| LUT | 153,733 | 56 % |
| FF | 124,777 | 23 % |
| DSP | 1,152 | 46 % |
| BRAM36 | 14.5 | 2 % |

| Stage | LUT | FF | DSP | BRAM36 |
|---|---|---|---|---|
| Conv1 | 38,916 | 32,270 | 0 | 0 |
| Conv2 (wired copy 33,951 LUT) | 44,030 | 47,737 | 0 | 0 |
| Conv3 | 49,325 | 30,933 | 1,152 | 0 |
| FC1 + FC2 (FC2 wired 4,974 LUT) | 21,456 | 13,639 | 0 | 14.5 |

**976,563 images/s** at 250 MHz (one per 256 cycles), 2.56 µs latency. RTL V2 (experiment 11) gives 231,911 images/s
with the same 1,152 DSPs: that is **4.2×** for 4.7× its LUTs.

The worst path is a single wire with no logic: Conv2's output register to Conv3's map buffer, 3.88 ns of routing
(98 % of the path). The two stages are placed far apart. A second register on that bus would give back most of the
margin.
