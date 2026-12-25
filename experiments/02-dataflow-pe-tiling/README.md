<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "I want per output stationary and row stationary I want to explore differint tiling techinches and different PE sizes 8x8 16x16 32x32 so we have 2 (os|rs) x 3 (pe sizes) x 4 tiling sizes" -->
# 02: Dataflow, array size and tiling

**Question:** which dataflow, array size and tile size run the TinyCNV convolutions best on the ZU9EG?

**Setup:** memories and ports from [experiment 01](../01-zu9eg-constraints/), searched over every combination of:

- **Dataflow:** output stationary (OS), row stationary (RS)
- **Array:** 8x8, 16x16, 32x32
- **Tiling:** output image split into 1, 2, 4 or 8 horizontal strips
- **Layer:** Conv1 (8-bit input as two 4-bit passes), Conv2 and Conv3: 98% of the network's MACs (2,801,664 of 2,867,840)

Two passes: **quick** searches all 72 combinations with 20,000 mappings each; **full** searches the
best tiling (lowest energy x cycles) of each layer, dataflow and array again with 80,000 mappings.
Compare designs using rows of the same pass.

`results.csv` corrects Timeloop's energy for what the hardware does around the MAC array:

- **Pooling:** GLB and DDR hold the pooled output, a quarter of what Timeloop writes.
- **Padding:** GLB and DDR hold the image without its zero border.
- **Thresholds:** their energy, BRAM and LUTs are added from [estimates](../../configs/thresholds.yaml),
  assuming the partial sums read together belong to one channel.

Cycles and the mapper's search are not corrected.

GLB and DDR ports are the same for every array size. Latency assumes 100 MHz for all of them.
Energy is relative, for comparing rows only.

**Files**

| What | Where |
| --- | --- |
| Axes, run commands | [config.yaml](config.yaml) |
| Architectures, energy tables, tiling | [timeloop/](timeloop/) |
| One row per search, with its pass | `results/results.csv` |
| Heatmaps | [plot.py](plot.py) |

**Result:** not run yet.
