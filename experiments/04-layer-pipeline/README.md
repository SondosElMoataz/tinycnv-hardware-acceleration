<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "wait for expr03 to finish and 04 then 05 then 06 with best seads from each ... try to pipeine ... multiple pe arrays for different functions eg. convolutions, diff imgs" -->
# 04: One PE array per layer, run as a pipeline

**Question:** what if every layer gets its own PE array, sized for that layer, and the arrays work on different
images at the same time? How many images per second do we get for a given number of PEs?

## The idea in plain words

Until now, one array ran all layers one after the other: Conv1, then Conv2, then Conv3, then FC1 and FC2.
One image took the sum of all layers, and the array was often half idle (Conv1 cannot fill a 48x32 RS array).

In a **layer pipeline** (FINN, DNNBuilder, Shen et al. ISCA 2017; see `docs/refs/`), each layer has its own array:

```
image 3 -> [Conv1 array] -> image 2 -> [Conv2 array] -> image 1 -> [Conv3 array] -> image 0 -> [FC array]
```

- **Throughput:** a new image finishes every *slowest-stage* cycles, not every *sum-of-layers* cycles.
- **Latency:** one image still passes through every stage, so it takes the sum of the stage times.
- **Each stage uses its own best dataflow:** Conv1 output stationary, Conv2 and Conv3 row stationary, FC1 and
  FC2 weight stationary (experiments 02 and 03).
- **Balancing:** the slowest stage sets the pace, so stages should take about the same time. A layer with more
  MACs gets more PEs.

## Seeds from experiment 03

- Memory: experiment 03's OnChip BRAM (no DDR), pooling in the layer shapes. Bank count from experiment 03's
  results (set in `config.yaml`).
- Dataflow and PE layout per layer: the winners of experiments 02 and 03, scaled to several array sizes.
- **Conv1, new (`conv1b`):** the 8-bit RGB input is two 4-bit halves. Until now they were done one after the
  other (2 passes). `conv1b` puts both halves on the PE rows at once (idea 1 in `docs/refs/ideas.md`), so Conv1
  takes half the cycles on twice the rows.

## What is searched

| Stage | Dataflow | Arrays (rows x columns) |
|---|---|---|
| Conv1 | OS | 16x16, 16x32, 16x64; conv1b: 32x32, 32x64 |
| Conv2 | RS | 12x32, 24x32, 48x32, 48x64 |
| Conv3 | RS | 24x32, 48x32, 48x64, 96x64 |
| FC1 + FC2 | WS | 16x16, 32x32, 64x64 (FC2 runs on FC1's array after it) |

19 Timeloop searches (conv stages with 16 BRAM banks, the FC stage with 64, one image). Then `pipeline.py` tries every combination of one array per stage and keeps, for each PE
budget, the one with the shortest slowest stage:

- 2,048 PEs;
- 2,520 PEs (one DSP per PE, all DSPs of the ZU9EG);
- 5,040 and 10,080 PEs (2 or 4 packed 4-bit MACs per DSP: experiment 05 checks this).

Run:

```
python experiments/04-layer-pipeline/make_arch.py experiments/04-layer-pipeline/config.yaml
uv run --locked --extra cpu python experiments/run_timeloop_expr.py experiments/04-layer-pipeline/config.yaml
uv run --locked --extra cpu python experiments/04-layer-pipeline/pipeline.py experiments/04-layer-pipeline/config.yaml
```

## Limits of the model

- Each stage is modelled with the full 64 KiB OnChip. A real stage only needs its weights and two buffers for
  its input (one being filled by the previous stage, one being read). The BRAM count is therefore overstated.
- Hand-over between stages is not modelled: a stage starts on an image only when the previous stage has
  finished it (whole-image pipeline). Experiment 06 looks at passing rows early to cut latency.

## Results

All 19 searches found a mapping with every PE busy, except the FC layers on big arrays. Charts and tables:
`results/pipeline.png`, `results/pipeline.csv`.

### Per stage (results.csv)

| Stage | Array: cycles per image |
|---|---|
| Conv1 | 16x16: 3,456; 16x32: 1,728; 16x64: 864 |
| Conv1, both input halves at once (conv1b) | 32x32: 864; 32x64: 432 |
| Conv2 (RS) | 12x32: 3,072; 24x32: 1,536; 48x32: 768; 48x64: 384 |
| Conv3 (RS) | 24x32: 1,536; 48x32: 768; 48x64: 384; 96x64: 192 |
| FC1 (WS, 64 banks) | 16x16: 256; 32x32: 65; 64x64: 65 (only 25% busy: the 64 banks are the limit) |
| FC2 | 1 to 4 |

Every convolution array works at 100%: doubling the PEs halves the cycles. On 32x32, conv1b does Conv1 in
864 cycles instead of experiment 03's 1,728: the second input half fills the 16 rows that were idle.

### pipeline.png: the best pipeline for each PE budget

| PE budget | Conv1 / Conv2 / Conv3 / FC arrays | Slowest stage | Images per second (100 MHz) | Latency |
|---|---|---|---|---|
| 2,048 | 16x32 / 12x32 / 24x32 / 16x16 | 3,072 | 32,600 | 6,596 cycles |
| 2,520 | 16x32 / 24x32 / 24x32 / 16x16 | 1,728 | 57,900 | 5,060 cycles |
| 5,040 | 16x64 / 48x32 / 48x32 / 16x16 | 864 | 115,700 | 2,660 cycles |
| 10,080 | 32x64 (conv1b) / 48x64 / 48x64 / 16x16 | 432 | 231,500 | 1,460 cycles |

Each bar in the chart is one stage; the longest bar sets the throughput.

- **With 2,520 PEs (one per DSP): 57,900 images per second.** Experiment 03's best single array did 30,900
  (32x32, 4 images at a time) and 24,400 for one image at a time.
- **The pipeline scales:** every doubling of the PE budget doubles the throughput, without batching.
- **Latency also drops** (5,060 to 1,460 cycles), because every stage gets faster.
- **The FC stage is never the bottleneck:** a 16x16 array with 64 banks (260 cycles) is enough every time.
- **Balancing is coarse.** RS arrays come in steps of 12 rows (C x 3 filter rows), so at 2,048 PEs Conv2 gets
  only 12x32 and is twice as slow as the other stages.

## What we learn

1. **Pipelining buys throughput by scaling, not by efficiency.** At 100% use, one PE does at most 30 images per
   second (100 MHz / 3.31 million MACs). Experiment 03's 32x32 array with batch 4 is already there (30.2 per
   PE); the pipelines reach 25 to 27 per PE, because their stages are not perfectly balanced. The win is that
   the pipeline keeps every PE busy on one image at a time as the budget grows, so it needs no batch and
   its latency falls.
2. **Conv1 needs its two input halves side by side** (conv1b). Otherwise, with its 16 output channels, it
   cannot use more than 16 rows.
3. **At the DSP limit (2,520), Conv1, Conv2 and Conv3 each need about a third of the PEs.** To go further we need
   more MACs per DSP: experiment 05.
4. The FC stage is cheap: 256 PEs and 64 banks.

Seeds passed to experiment 05: every stage array above, with Conv2, Conv3 and FC1 packed 2 or 4 MACs per DSP.
