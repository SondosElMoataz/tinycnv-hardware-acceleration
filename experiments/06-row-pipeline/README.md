<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "try to move data closer ... try to pipeine ... wait for expr03 to finish and 04 then 05 then 06 with best seads from each" (idea 4 of docs/refs/ideas.md) -->
# 06: Pass rows, not whole images, between the pipeline stages

**Question:** in experiments 04 and 05 a stage starts on an image only when the previous stage has finished the
whole image. If each stage hands over every finished row at once, how much shorter is the latency of one image,
and how much smaller can the buffers between stages be?

## The idea in plain words

- A 3x3 convolution followed by 2x2 pooling needs only 4 input rows to make one pooled output row. So Conv2 can
  start as soon as Conv1 has made its first few rows, instead of waiting for all 16 (Alwani et al., MICRO 2016,
  "fused-layer"; TGPA, Stream, LoopTree; see `docs/refs/`).
- FC1 can start too: each pooled row of Conv3 is 256 of FC1's 1,024 inputs, so FC1 adds them to its 64
  partial sums as they arrive.
- **Throughput does not change** (the slowest stage still takes the same cycles per image). Only the latency
  and the buffers change.
- **Moving data closer:** a stage no longer needs the whole previous feature map (twice, one written while the
  other is read) in the big OnChip memory. A few rows are enough, so they can sit in a small buffer next to the
  array.

## Seeds from experiment 05

The 2,520-DSP design with up to 4 MACs per DSP: Conv1 32x32 (both 4-bit input halves at once), Conv2 48x8 with 4
lanes, Conv3 48x8 with 4 lanes, FC 16x4 with 4 lanes. Same memory as experiments 03 to 05.

## What is searched

- Each stage once on the whole image (`tile: image`, a check against experiments 04 and 05) and once on one pooled
  output row (`tile: row`; FC1 on 256 inputs, `fc1_row`). 8 Timeloop searches.
- `latency.py` simulates the row hand-over. Pooled row r of a convolution starts when the previous stage has
  finished row 2r+2 (the last input row it needs) and the stage is free. FC2 (4 cycles, from experiment 04) runs at
  the end.
- It also prints images per second and latency at 100, 200 and 300 MHz. Only the clock changes; the clock a real
  design reaches is a physical question.

Run:

```
python experiments/05-dsp-packing/make_arch.py experiments/06-row-pipeline/config.yaml
uv run --locked --extra cpu python experiments/run_timeloop_expr.py experiments/06-row-pipeline/config.yaml
uv run --locked --extra cpu python experiments/06-row-pipeline/latency.py experiments/06-row-pipeline/config.yaml
```

## Results

All 8 searches found a mapping with every PE busy. Files: `results/latency.png`, `results/latency.csv`,
`results/summary.csv`.

### Rows cost the same cycles as whole images

| Stage | One row | Rows | Rows x one row | Whole image |
|---|---|---|---|---|
| Conv1 (32x32) | 54 | 16 | 864 | 864 |
| Conv2 (48x8, 4 lanes) | 96 | 8 | 768 | 768 |
| Conv3 (48x8, 4 lanes) | 192 | 4 | 768 | 768 |
| FC1 (16x4, 4 lanes) | 64 | 4 | 256 | 256 |

The arrays stay 100% busy on a single row, so cutting the work into rows costs no cycles. The whole-image runs give
exactly the cycles of experiments 04 and 05, so the arch with lanes reproduces them.

### latency.png: when each row is computed

Each coloured block is one row on one stage; the grey bars are the old whole-image pipeline.

- **Latency of one image: 1,358 cycles instead of 2,660, about half** (13.6 µs instead of 26.6 µs at 100 MHz).
- Conv2 starts after Conv1's third row (cycle 162), Conv3 after Conv2's third row, and FC1 after Conv3's first
  row. All four stages work on the same image at the same time.
- **Throughput stays at 115,700 images per second at 100 MHz** (864-cycle interval). It is 231,500 at 200 MHz and
  347,200 at 300 MHz, if the design reaches those clocks.

### Buffers between stages (latency.csv)

| Input of | Whole image, two copies | Rows (4 being read + 2 being written) |
|---|---|---|
| Conv2 | 8,192 codes (4 KiB) | 1,536 codes (768 B) |
| Conv3 | 4,096 codes (2 KiB) | 1,536 codes (768 B) |
| FC1 | 2,048 codes | none (64 partial sums in FC1's array) |

- Conv2's input buffer shrinks 5x. Conv3's input has only 8 rows, so 6 rows is most of it (2.7x smaller).
- Every inter-stage buffer is now under 1 KiB. That fits in a few LUTRAMs or one BRAM next to each array, instead
  of going through the shared OnChip memory.

### Energy cost

Row tiles read the weights and the input rows that overlap between neighbouring rows more often. Per image, Conv1
goes from 1.34 to 1.70 million units (+27%: 16 small rows). Conv2 rises by 5%, and Conv3 and FC1 stay the same or
fall slightly.

## What we learn

1. **Row hand-over halves the latency for free in cycles:** 2,660 to 1,358 cycles, same throughput, same arrays.
2. **The inter-layer data can live next to the arrays.** The buffers drop to under 1 KiB per stage, so only the
   weights need the big OnChip memory.
3. **It costs some energy on Conv1** (+27%): its rows are small, so weights and overlapping input rows are reread
   16 times. Two-row tiles for Conv1 would be a middle ground.
4. **Conv1 is still the slowest stage** (864 cycles per image). It sets both the throughput and the start of the
   pipeline.
