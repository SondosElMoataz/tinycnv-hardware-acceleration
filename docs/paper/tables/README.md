<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). -->
# Paper tables

[evidence.md](evidence.md) holds the full internal tables with sources and evidence levels. The `.tex` files are the condensed versions; `ieeeconf.tex` uses all except `modeled-designs.tex`.

## Inventory

| File | Label | Width | Content | Evidence | Section of the outline | Open |
| --- | --- | --- | --- | --- | --- | --- |
| `workload.tex` | `tab:workload` | Column | Work per layer, WS against OS, Amdahl limits | E3-E5 | Workload and roofline | I8 |
| `modeled-designs.tex` | `tab:modeled-designs` | Page | Experiments 00-13 with results and outcome | E6 | Start of the architecture sections | I2, I3 |
| `design-space.tex` | `tab:design-space` | Column | RTL V2 candidates, modeled against built. **Keep when cutting** | E7 | Layer-reused architecture | I4 |
| `ablations.tex` | `tab:ablations` | Column | Zero gating | E8 | Ablations | - |
| `dsp-packing-ablation.tex` | `tab:dsp-packing-ablation` | Column | DSP packing on one PE group | E8 | Ablations | I5 |
| `finn-folding.tex` | `tab:finn-folding` | Column | Folding and cost per layer, both FINN designs | E9 | FINN | I6 |
| `memory.tex` | `tab:memory` | Column | Weight storage, BRAM and input traffic | E11 | Memory and I/O | I1, I7 |
| `built-designs.tex` | `tab:built-designs` | Page | Required three-way matrix: GPU, baseline, RTL V2, pipeline, both FINN designs | E4, E10, E12 | Overall comparison | I1 |
| `memory-interface.tex` | `tab:memory-interface` | Column | RTL V2 with its memory interface | E13 | Results, own subsection | I7 |

Internal only: model and training (E1), quantization (E2), implementation details, power by resource and stage (E10). If space is short, shorten
`workload.tex` (b) first, then the storage rows of `memory.tex`.

## Corrections to the earlier tables of `ieeeconf.tex`

| Table | Was | Now | Reason |
| --- | --- | --- | --- |
| Modeled | 3,237 cycles, batch 4 | 3,233 | 3,237 is the mean of two runs (3,233 and 3,241) |
| Modeled | "Best single array" 4,032 | Marked Conv1-3 only | The FC layers are missing in that step |
| Modeled | 432 cycles with $4{\times}1$ packing | 432 cycles with $2{\times}2$ packing | $4{\times}1$ does not fit a DSP48E2; $2{\times}2$ gives the same cycles (experiment 08) |
| Modeled | Empty row "Rows between stages" | 864 cycles, latency 2,660 -> 1,358 | Results exist |
| Modeled | 110k LUT | Marked as partial | Covers thresholds and unpacking only |
| Modeled | BRAM36 42-88 for shared line buffers | 42 | 88 belongs to the ping-pong buffers |
| Built | Baseline 80,974 cycles, 585 uJ | 84,048 cycles, 608 uJ | Same boundary as the other designs, with image loading |
| Built | FINN 755 DSP, 58.1k LUT, 250 MHz | Both verified FINN designs | No retained evidence for the old row |
| Built | One energy column | Batch 1 and streaming | The order of the designs changes between them |

## Unresolved issues

| # | Issue | Affects | Needed |
| --- | --- | --- | --- |
| I1 | Pipeline (12): power, energy and GOPS/W are **provisional**. The activity converter has the bus-index bug that was corrected for FINN; its effect here is unknown (E10). The six false output pulses after reset are a separate, unfixed start-up bug outside the power window | `built-designs`, `memory` | Convert the VCD again with the corrected converter, or keep the mark; state the false pulses |
| I2 | `e13/README.md` on `main` describes only `e12_max`, which has no retained reports. The results of the two verified designs are on `main`; the FINN README and flow are only on `rtl-v2-accelerator` | FINN section | Cite `results/finn/` |
| I3 | Interval and latency of the baseline with loading are derived, not simulated as one run | `modeled-designs`, `built-designs` | None, if stated |
| I4 | 43 of 64 Timeloop runs finished. The five selected designs are complete, the three extras are not. 16x8x36 and 32x8x27 are a near tie, and the latter was never routed | `design-space` | State it in the text |
| I5 | **Closed for packing on against off** (`P_packing_off`, `P_packing_on`). LUT multipliers and unpacking every product were never routed | `ablations` | None; do not claim the other two variants |
| I6 | `v2_resources`: 7 correct netlist images in `netsim.txt` and `results.json`, 4 in `finn/README.md`. The tables use 7. The frames are distinct test images: `finn/flow/stream_vectors.py` packs 8 by default and `finn/run.sh` does not change it. The earlier C++ and stitched-IP RTL simulations used 2 | E10 | Correct the README |
| I7 | **Closed for RTL V2 in simulation and routing** (E13). Open: experiment 14 designs the interface of the pipeline (PS, DDR, AXI DMA), and is simulated with a stand-in for the pipeline (16 images, 256 cycles each); the pipeline itself was not simulated in it and nothing is routed; FINN has none; no DDR or board run; on-chip accesses and data movement energy were not measured. The pipeline cannot stall its input | `memory`, `memory-interface` | State as limitations |
| I8 | **Reconciled.** The Timeloop comparison stores the 8-bit pixels as 4-bit words. The baseline RTL has 8-bit input lanes, so Conv1 needs the same 6,912 issue cycles. 13,824 holds only for 4-bit multipliers with two passes (E5). No WS run with 8-bit pixels exists for the 8x8 array | `workload` | Stated in the text and the caption |
| I9 | The mean GPU clock was 585 MHz in three of four runs and 1,490 MHz for FP32 at batch 64; the maximum is 1,590 MHz. `results/comparison.md` on `main` is corrected, the copy on `rtl-v2-accelerator` still says "1,590 MHz boost". GPU power is the board, FPGA power the chip. GPU W4A4 is simulated in floating point | `built-designs` | Stated in the notes |
| I10 | FINN `v2_throughput_optimized`: 94.8% of nets have activity; Vivado prints 95%. Its placement, routing and power ran outside the FINN container | E10 | State it if space allows |
| I11 | Batch-1 energy uses streaming power for RTL V2, the pipeline and FINN | `built-designs` | State it in the text |
| I12 | W4A4 accuracy varies from 81.53% to 81.63% by device and batch size; the hardware reference is 81.62% | `built-designs` | Use 81.62% for FPGA designs |

The manuscript uses its own table of modeled designs; `modeled-designs.tex` is not included in it and holds the extended version.
