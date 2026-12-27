<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "Before writing the manuscript, prepare all the required tables. [...] Provide an inventory of the prepared tables, their sources, unresolved issues and recommended placement." -->
# Paper tables

[evidence.md](evidence.md) holds the full internal tables with sources and evidence levels. The `.tex` files are the condensed versions, used by `ieeeconf.tex`.

`modeled-designs` and `built-designs` replaced the two earlier tables of `ieeeconf.tex` and kept their labels.

## Inventory

| File | Label | Width | Content | Evidence | Section of the outline | Open |
| --- | --- | --- | --- | --- | --- | --- |
| `workload.tex` | `tab:workload` | Column | Work per layer, WS against OS, Amdahl limits | E3-E5 | Workload and roofline | I8 |
| `modeled-designs.tex` | `tab:modeled-designs` | Page | Experiments 00-13 with results and outcome | E6 | Start of the architecture sections | I2, I3 |
| `design-space.tex` | `tab:design-space` | Column | RTL V2 candidates, modeled against built. **Keep when cutting** | E7 | Layer-reused architecture | I4 |
| `ablations.tex` | `tab:ablations` | Column | Zero gating; DSP packing | E8 | Baseline and DSP packing | I5 |
| `finn-folding.tex` | `tab:finn-folding` | Column | Folding and cost per layer, both FINN designs | E9 | FINN | I6 |
| `memory.tex` | `tab:memory` | Page | Storage, ports, theoretical bandwidth | E11 | Architecture, discussed again in the evaluation | I7 |
| `built-designs.tex` | `tab:built-designs` | Page | Final comparison: GPU, baseline, RTL V2, pipeline, both FINN designs | E4, E10, E12 | Evaluation | I1, I9 |

Internal only: model and training (E1), quantization (E2), implementation details, power by resource and stage (E10). Together the seven tables take about 1.4 pages. If space is short, shorten
`workload.tex` (b) first, then the storage rows of `memory.tex`.

## Corrections to the earlier tables of `ieeeconf.tex`

| Table | Was | Now | Reason |
| --- | --- | --- | --- |
| Modeled | 3,237 cycles, batch 4 | 3,233 | 3,237 is the mean of two runs (3,233 and 3,241) |
| Modeled | "Best single array" 4,032 | Marked Conv1-3 only | The FC layers are missing in that step |
| Modeled | 432 cycles as a normal step | Marked rejected | Not possible in a DSP48E2 |
| Modeled | Empty row "Rows between stages" | 864 cycles, latency 2,660 -> 1,358 | Results exist |
| Modeled | 110k LUT | Marked as partial | Covers thresholds and unpacking only |
| Modeled | BRAM36 42-88 for shared line buffers | 42 | 88 belongs to the ping-pong buffers |
| Built | Baseline 80,974 cycles, 585 uJ | 84,048 cycles, 608 uJ | Same boundary as the other designs, with image loading |
| Built | FINN 755 DSP, 58.1k LUT, 250 MHz | Both verified FINN designs | No retained evidence for the old row |
| Built | One energy column | Batch 1 and streaming | The order of the designs changes between them |

## Unresolved issues

| # | Issue | Affects | Needed |
| --- | --- | --- | --- |
| I1 | Pipeline (12): the routed netlist gives 6 false output pulses in cycles 1-6 after reset (bench FAIL, 60 logits); images 0-9 are then correct. Cause not found. Power, energy and GOPS/W are final: the power window (frames 4-5) starts after the pulses | `built-designs`, `memory` | State it if space allows |
| I2 | `e13/README.md` on `main` describes only `e12_max`, which has no retained reports. The verified FINN results are only on `rtl-v2-accelerator` | `modeled-designs` | Bring the results to the paper branch or cite the commit |
| I3 | Interval and latency of the baseline with loading are derived, not simulated as one run | `modeled-designs`, `built-designs` | None, if stated |
| I4 | 43 of 64 Timeloop runs finished. The five selected designs are complete, the three extras are not. 16x8x36 and 32x8x27 are a near tie, and the latter was never routed | `design-space` | State it in the text |
| I5 | DSP packing ablation has no results | `ablations` | Route `V1_lut_9`, `V1_split_9`, `V1_chain_9` |
| I6 | `v2_resources`: 7 correct netlist images in `netsim.txt` and `results.json`, 4 in `finn/README.md`. The tables use 7. The frames are distinct test images: `finn/flow/stream_vectors.py` packs 8 by default and `finn/run.sh` does not change it. The earlier C++ and stitched-IP RTL simulations used 2 | E10 | Correct the README |
| I7 | No design was run with AXI or DDR, and on-chip accesses were not counted. The pipeline needs 3.0 GB/s without a gap, because its input has no ready signal; an input buffer would be needed on a real system | `memory` | Memory interface and data movement study |
| I8 | WS against OS uses 4-bit pixels in Conv1. With 8-bit pixels, Conv1 needs 13,824 OS cycles, not 6,912 | `workload` | State it (in the caption) |
| I9 | Three of four GPU runs stayed at 585 MHz, but `V2:results/comparison.md` labels them "1,590 MHz boost". GPU power is the board, FPGA power the chip. GPU W4A4 is simulated in floating point | `built-designs` | State it (in the notes) |
| I10 | FINN `v2_throughput_optimized`: 94.8% of nets have activity; Vivado prints 95%. Its placement, routing and power ran outside the FINN container | E10 | State it if space allows |
| I11 | Batch-1 energy uses streaming power for RTL V2, the pipeline and FINN | `built-designs` | State it in the text |
| I12 | W4A4 accuracy varies from 81.53% to 81.63% by device and batch size; the hardware reference is 81.62% | `built-designs` | Use 81.62% for FPGA designs |

After the merge with `main`, the manuscript uses the tables of `main` for modeled and built designs. `modeled-designs.tex` and `built-designs.tex` here are not included in it; they hold the corrected and extended versions.
