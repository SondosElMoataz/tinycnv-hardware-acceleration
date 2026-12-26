<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "starting writing new expirment it should contain all fixes (it should put all W, A on BRAMs not DDR) it should work with batchs it should make FC1 use multiple BRAMs for banking ... I think we need to add pooling yes"; rewritten after "I dont understand a word in README can you write it so student understand it easier"; seeds after "update expr03 to get best seeds from expr02" -->
# 03: Whole network on chip, with pooling and the FC layers

**Question:** if all weights and activations stay in on-chip memory (BRAM), how fast is the whole TinyCNV? How many
BRAM blocks do we need to read in parallel, and does processing several images together (batching) help?

## What changes compared with experiment 02

- **No DDR.** In experiment 02, weights and activations came from the board's DDR memory, outside the chip. Now they
  all live in on-chip memory, called **OnChip** (64 KiB of BRAM). Only the 3 KB input image would come from DDR,
  once per image; that is ignored here.
- **BRAM banks.** One BRAM block gives 64 bits per cycle, which is 16 four-bit numbers. To read more per cycle, we
  put several blocks side by side and read them together. We try **4, 16 and 64 banks** (64, 256 and 1,024
  numbers per cycle).
  - This is also a **bandwidth sensitivity** test. If adding banks no longer makes a layer faster, we have
    enough banks for it.
- **Max-pooling is included.** Each layer stores only its pooled output (a quarter of the pixels).
  - The 2x2 pooling window is modelled as two extra loops, U and V. They are handled like the filter loops.
  - Timeloop counts them as additions. Taking a maximum costs the same data movement.
- **The FC layers are included.** FC1 has 65,536 weights; every weight is used only once per image.
  - FC1's speed is therefore set by how fast weights can be read, which is why it needs many banks.
  - FC1 and FC2 run **weight stationary**: each PE keeps its weights; the input values pass by.
- **Batching.** We try 1, 4 and 16 images at once. Each weight read from memory is then used for every image,
  so weight reads per image drop by that factor.

## What is searched

- **Arrays, seeded from experiment 02.** We take its three winning designs and keep the exact way each one spread
  the loops over the PEs (its best mapping), so the search starts from what already worked:
  - 16x32 OS: the fastest Conv1 there with every PE busy (1,728 cycles on half the PEs of 32x32).
  - 32x32 OS: the fastest whole network there (4,032 cycles).
  - 48x32 RS: the fastest Conv2 and Conv3 there (768 cycles each).
  - All three run FC1 and FC2 weight stationary.
  - Pooling splits experiment 02's output loops: its 32 output columns are now 16 pooled columns (Q) x the 2-wide
    window (U), so the same PEs do the same work.
- **Layers:** Conv1, Conv2, Conv3, FC1, FC2.
- **Banks:** 4, 16, 64.
- **Batch:** 1, 4, 16.
- **Total:** 3 x 5 x 3 x 3 = 135 Timeloop searches.

Files: `config.yaml` (what to search) and `timeloop/` (layer sizes, memory layout, dataflow rules).

Run: `uv run --locked --extra cpu python experiments/run_timeloop_expr.py experiments/03-onchip-pool-fc/config.yaml`

## Results

126 of 135 searches found a mapping. The 9 missing ones are Conv1 with 16 images: 16 images of Conv1
activations do not fit in the 64 KiB OnChip (Timeloop: "capacity" failures). Charts: `plot.py` writes
`results/cycles.png` and `results/network.png`.

### cycles.png: cycles per image of each layer against the number of BRAM banks

- **Conv1, Conv2, Conv3: flat lines.** More banks do not make the convolutions faster. Even with 4 banks, the
  OnChip port is busy for at most the whole run (32x32 OS) and usually much less (48x32 RS Conv2: busy 288 of
  768 cycles). The convolutions are limited by the number of PEs, not by BRAM.
- **FC1: falls 4x for every 4x banks** (32x32, one image: 1,040, 260, 65 cycles at 4, 16, 64 banks). Every FC1
  weight is read once, so FC1 is limited by how many weights per cycle the banks give (65,536 weights / (16 x
  banks) cycles). With 64 banks it takes 65 cycles, about 1.5% of the network.
- **Batching helps FC1 only.** With 4 images, each weight read is used 4 times, so 16 banks already give 72
  cycles per image. For the convolutions the cycles per image stay the same, with one exception: 32x32 OS
  Conv1 drops from 1,728 to 864 because the second image fills the 16 idle PE rows.
- **FC2 is negligible** (1 to 11 cycles).

### network.png: the whole network (Conv1 to FC2), cycles per image

- **Best: 32x32 OS, 4 images at once, 16 or 64 banks: 3,233 to 3,241 cycles per image** (about 30,900 images
  per second at 100 MHz).
- **Best for one image: 32x32 OS with 64 banks, 4,099 cycles.** 48x32 RS is behind (4,675) because its Conv1 takes
  3,072 cycles (only 9 rows can work, as in experiment 02), even though its Conv2 and Conv3 are the fastest
  (768 each).
- **16x32 OS is the slowest (6,466):** half the PEs, so Conv2 and Conv3 take twice as long.

## What we learn

1. **With weights and activations on chip, BRAM bandwidth is not the limit for the convolutions.** 4 banks
   are enough for them; only FC1 needs more banks (64 for one image) or a batch.
2. **No single array is best for every layer.** 32x32 OS wins Conv1, 48x32 RS wins Conv2 and Conv3. This is the
   reason for experiment 04: give every layer its own array.
3. **Batching mainly fills PEs that would otherwise be idle** (Conv1 on 32x32) and reuses FC1 weights. It costs
   memory: 16 images do not fit.
4. **Energy per image barely changes** with banks or batch. Once the data is on chip, the partial-sum
   register files in the PEs take more than half of it (Conv2: 0.95 to 0.99 of 1.7 million units) and the MACs
   about a quarter; OnChip BRAM is only 1 to 8%.

Seeds passed to experiment 04: 16 banks for the convolution stages, 64 banks for the FC stage, one image.
