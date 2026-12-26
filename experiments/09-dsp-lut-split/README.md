<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "let's think of DSPs, and LUTS how to distribute both on layers the best way ... yes do expr09 vivado is available" -->
# 09 — DSPs and LUTs together

Until experiment 08 every MAC ran on a DSP and most of the 274k LUTs were idle. Here LUTs compute too.

1. `synth.py` writes LUT compute blocks in SystemVerilog and synthesizes each out of context in Vivado 2026.2
   (`-max_dsp 0`, 100 MHz, synthesis + `opt_design`, not placed or routed):
   - **generic**: 16 multipliers with weights as inputs (any weights), adder tree, accumulator.
   - **const**: one copy of a whole layer with the **trained weights wired in** (`artifacts/seed42-v1/hw`):
     all M outputs of one output position per cycle. 20 % of the weights are 0 and most others are ±1 or ±2^k,
     so most multipliers vanish or become shifts.
2. `split.py` shares DSPs and LUTs between the stages. A stage = up to 3 of experiment 08's DSP arrays
   (centred activations) + LUT blocks; each part works on its own images. Limits: 2,520 DSPs, 912 BRAM36,
   80 % of the LUTs (20 % left for control and routing). LUT blocks also pay one threshold unit per output
   per cycle and BRAM ports for their inputs.

## Vivado results (`results/vivado/`, `results/blocks.csv`)

| Block | LUTs | FFs | MACs per cycle | LUTs per MAC | Slack at 10 ns |
|---|---|---|---|---|---|
| generic 4×4 | 562 | 209 | 16 | 35.1 | +8.3 ns |
| generic 8×4 (Conv1) | 710 | 293 | 16 | 44.4 | +7.4 ns |
| Conv1, weights wired | 5,344 | 2,475 | 432 | 12.4 | +7.5 ns |
| Conv2, weights wired | 28,466 | 15,114 | 4,608 | 6.2 | +8.1 ns |
| Conv3, weights wired | 115,727 | 61,817 | 18,432 | 6.3 | +7.9 ns |

## Best split (`results/split.csv`, 100 MHz)

| Scenario | Cycles per image | Images/s | DSP | LUT | BRAM36 |
|---|---|---|---|---|---|
| DSP only | 384 | 260k | 2,432 | 74k | 241 |
| DSP + generic LUT MACs | 209 | 478k | 2,496 | 217k | 754 |
| **DSP + weights-wired layers** | **128** | **781k** | 2,496 | 183k | 314 |
| DSP + both | 123 | 813k | 2,464 | 213k | 296 |

Weights-wired split: Conv1 = 8 copies of const_conv1, Conv2 = 2 copies of const_conv2, Conv3 = 3 × 48x16 DSP
arrays (2,304 DSPs), FC = 3 × 16x4 DSP arrays at batch 2.

## What we learn

- Wiring the weights in makes a LUT MAC 5–6× cheaper than a generic one (6.2 vs 35 LUTs).
- Layers with few weights and much reuse (Conv1, Conv2) go to LUTs; Conv3 (18k weights) and FC1 stay on DSPs.
  A wired Conv3 would fit alone (116k LUTs) but leaves nothing for the other layers.
- The weights-wired split is 3× experiment 08 (781k vs 260k images/s) on the same chip.
- Generic LUT MACs help less (478k) and need many BRAM ports (754 blocks).

## Limits

- Synthesis only; LUT counts and timing can change after placement and routing, and a chip 67 % full in LUTs
  may not route at 100 MHz.
- A wired-weight design must be rebuilt for new weights.
- Line buffers, pooling, control and the routing of 8 Conv1 copies are not counted (the 20 % reserve).
- Every DSP array still has its own full buffer (experiment 08); Conv3's 3 arrays each read 16 banks.
