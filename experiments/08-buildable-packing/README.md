<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes setup 08, try both ... did we start putting all layers in one chip or still assuming each has its own full chip" -->
# 08 — Buildable DSP packing, whole chip

Experiment 05 packed 4 MACs into a DSP48E2 as 4 output channels sharing one activation. That needs 4
weights in the 27-bit A port, 7 bits apart, and a 4×4 product needs 8 bits, so it cannot be built.
A 27×18 multiply does fit **2×2**: `(a0 + a1·2^22)(w0 + w1·2^11)` gives four products 11 bits apart.

| Layer | Lanes per DSP | MACs per DSP |
|---|---|---|
| Conv1 | 2 output channels × full 8-bit pixel (1×2, 22-bit fields) | 2 |
| Conv2, Conv3 | 2 output channels × 2 pooled columns | 4 |
| FC1 | 2 output neurons × 2 images (batch 2) | 4 |

**Chain length.** Packed sums can only grow so far before a lane spills into the next one. Products of
`2^(s-1) / largest product` fit in an s-bit field:

- unsigned activations (0..15, products −120..105): **8**
- centred activations (stored as a−8, −8..7, products −56..64): **15**. Exact: `Σw·(a'+8) = Σw·a' + 8·Σw`,
  the second term goes into the thresholds, no retraining.

After that many products the lanes leave the DSPs and are added in LUTs (~30 LUTs per lane, an estimate).

**Whole chip.** `pipeline.py` adds every stage and every copy (as in experiment 07) and keeps only designs
that fit 2,520 DSPs, 912 BRAM36 and 274k LUTs (thresholds + unpacking).

## Results

Timeloop gives the same cycles as experiment 05's pack 4 for every array (13/13 mappings found):
the 2×2 lanes are as fast as the unbuildable 1×4 ones.

| | Unsigned (chain 8) | Centred (chain 15) |
|---|---|---|
| Throughput | 260.4k images/s | 260.4k images/s |
| Arrays | Conv1 8x64 + 8x32, Conv2 48x16, Conv3 48x16, FC 16x4 (batch 2) | same |
| DSP | 2,368 / 2,520 | 2,368 |
| BRAM36 | 269 / 912 | 269 |
| LUT (thresholds + unpacking) | 110k / 274k | 92k |
| Unpacking LUT in Conv2, Conv3 | 24.7k each | 15.5k each |

## What we learn

- Experiment 07's 260.4k images/s holds with packing that a DSP48E2 can do, and the whole pipeline fits
  one ZU9EG in DSPs, BRAM and logic LUTs.
- Centred activations cut the unpacking logic by about 40% for free.
- BRAM is not the limit: 269 of 912 blocks even with a full buffer per array.
- The register files, sized by Timeloop at depth 32, would need 246k LUTRAM (chip: 144k). The mappings fill
  only part of them, so this is an upper bound, but it has to be checked in RTL.
- Conv1's 58k threshold LUTs are an overcount: the model gives every accumulator lane its own comparators,
  but Conv1 emits only ~10 outputs per cycle.
