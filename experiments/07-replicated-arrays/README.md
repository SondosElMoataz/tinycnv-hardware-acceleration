<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "multiple pe arrays for different functions eg. convolutions, diff imgs ... current status also continue on expirements" -->
# 07: Several arrays per stage, each on its own image

**Question:** after experiment 05, about 400 of the 2,520 DSPs are unused. Array sizes come in steps of 2x, so no
stage can grow by just a bit. What if a stage holds two or three arrays, possibly of different sizes, that take
turns on the incoming images?

## The idea in plain words

- A stage with two arrays of 432 and 864 cycles per image finishes 1/432 + 1/864 images per cycle. That is one
  image every 288 cycles on average: the faster array takes two images for every one the slower array takes.
- This fills the budget in smaller steps than doubling one array (SCALE-Sim, TANGRAM; idea 6 in
  `docs/refs/ideas.md`).
- No new Timeloop search is needed: each array works alone on its image, so its cycles are the ones Timeloop
  already found in experiments 04 and 05.

## What is computed

`replicas.py` reads the per-layer results of experiments 04 and 05 (including config2). For each stage it lists
every set of up to 3 arrays, and for each DSP budget it keeps the shortest slowest-stage time that fits.

Run: `uv run --locked --extra cpu python experiments/07-replicated-arrays/replicas.py experiments/07-replicated-arrays/config.yaml`

## Results

`results/replicas.png`, `results/replicas.csv`:

| DSPs | Packing | Conv1 | Conv2 | Conv3 | FC | Slowest stage | DSPs used | Images per second |
|---|---|---|---|---|---|---|---|---|
| 1,260 | up to 4 | 8x32 p4 | 48x8 p4 | 48x8 p4 | 16x4 p4 | 864 | 1,088 | 115,700 |
| 2,520 | none | 16x32 | 24x32 | 24x32 | 16x16 | 1,728 | 2,304 | 57,900 |
| **2,520** | **up to 4** | **8x64 p4 + 8x32 p4** | **48x16 p4** | **48x16 p4** | **16x4 p4** | **384** | **2,368** | **260,400** |

- **2,520 DSPs: 260,400 images per second, 12% more than experiment 05** (231,500). Conv1 gets a second, smaller
  array and drops from 432 to 288 cycles per image, so Conv2 and Conv3 (384) set the pace.
- The best possible with every one of the 2,520 DSPs doing 4 MACs at 100% would be 3.31 million MACs / 10,080 =
  328 cycles, or 305,000 images per second. This design reaches 85% of that.
- At 1,260 DSPs, and without packing, a second array does not help: no combination fits.

## Limits of the model

- The arrays of one stage share the OnChip BRAM ports. Experiments 03 and 05 show that the convolutions use only a
  fraction of 16 banks, but this is not checked for the combined arrays.
- Images can finish out of order (the faster array overtakes), and an image's latency depends on which array it
  got.
- Each array needs its own copy of the stage's weights or a shared read port. Weights are small (Conv3: 18,432
  codes, 9 KiB).

## What we learn

1. **Several arrays per stage are a cheap way to use the last DSPs:** +12% here.
2. **The pipeline is now nearly balanced and near the DSP limit** (85% of the ideal). Remaining gains must come
   from the clock (2x at 200 MHz) or from MACs that do not use DSPs (LUTs), which are physical questions.
