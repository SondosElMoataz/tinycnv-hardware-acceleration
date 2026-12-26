<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "expr10 will be advanced buffering ... yes start" -->
# 10 — Buffering

The buffers of experiment 09's best design (DSP + weights-wired LUT layers, 128 cycles per image, 781k images/s
at 100 MHz). Experiments 04–09 gave every DSP array its own 64 KiB buffer holding everything; here every
activation and weight buffer is sized on its own, under four schemes that each add one idea.

| Stage | Copies | Work per copy | How copies split the work |
|---|---|---|---|
| Conv1 | 8 weights-wired LUT copies | 1,024 cycles per image | rows (16 pooled rows / 8) |
| Conv2 | 2 weights-wired LUT copies | 256 | rows (8 / 2) |
| Conv3 | 3 DSP arrays 48x16 | 384 | images (4 rows do not divide by 3) |
| FC1 | 3 DSP arrays 16x4, batch 2 | 516 per 2 images | images |

**BRAM rule.** A buffer needs `max(capacity / 36 Kbit, read bits per cycle / 72)` BRAM36: one block gives one
72-bit read and one 72-bit write per cycle (simple dual port). Read rates: one input column per cycle for the
LUT copies; Timeloop's OnChip reads per cycle for the DSP arrays (experiment 08's mappings).

## Results (`results/summary.csv`, `results/buffers.csv`)

| Scheme | Idea | BRAM36 | of which weights | Latency (100 MHz) |
|---|---|---|---|---|
| ping-pong | every copy: 2 whole input images and its own weights | 88 | 57 | 2,050 cycles, 20.5 µs |
| line buffers | copies split by rows share a ring of the rows still needed | 80 | 57 | **648 cycles, 6.5 µs** |
| one image + rows | image-split copies keep 1 image + 4 rows, not 2 images | 80 | 57 | 648, 6.5 µs |
| lock-step weights | image-split copies run in step and read each weight once | **42** | 19 | 1,160, 11.6 µs |

## What we learn

- **The whole pipeline needs 42–88 BRAM36, not the 314 that experiment 09 counted** (a full buffer per array).
  About 830 of 912 blocks stay free for more banks, copies or weights-wired layers that need wide inputs.
- **Bandwidth, not capacity, sets the BRAM count.** TinyCNV's feature maps are 4–25 Kbit, below one block;
  what costs blocks is the read width (Conv1's 8 copies read 576 bits per cycle). That is why keeping one
  image instead of two saves nothing here.
- **Weights take most of the BRAM**: Conv3's row-stationary mapping reads every weight 4 times per image
  (768 bits per cycle per array). Running the 3 Conv3 arrays and 3 FC arrays in lock-step shares one weight
  stream: 57 → 19 blocks, but an image waits up to 2 intervals for its partners (+512 cycles of latency).
- **Row hand-over cuts latency 3×** (20.5 → 6.5 µs) at no BRAM cost; Conv1 and Conv2 split by rows finish
  one image in 128 cycles instead of 1,024 and 256. For scale: RTL V2 (experiment 11) takes 6.3 µs at 250 MHz.
- Next lever: fewer weight reads (keep Conv3's weights in the PEs, or split its copies by output channels),
  which removes the bandwidth that lock-step trades for latency.

## Limits

- Analytical: no Timeloop search, no RTL. Read rates of the DSP arrays come from experiment 08's mappings.
- Bank conflicts are not modelled: the rule assumes the data of one cycle can be spread over the blocks.
- Weights-wired layers have no weight memory; their reads are only activations.
