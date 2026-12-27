<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). -->
# Evidence tables

Internal reference for the paper tables. Every paper table takes its numbers from here; open issues (I1, I2, ...) are in [README.md](README.md).

**Sources.** Paths are relative to the repository root at `main` = `b474959`. `V2:` marks a file that exists only on `rtl-v2-accelerator` = `12b0634`; read it with
`git show 12b0634:<path>`. `eNN` is short for the directory `experiments/NN-*`.

**Evidence levels**

| Code | Meaning |
| --- | --- |
| A | Analytical model or Timeloop |
| S | Synthesis only |
| R | RTL simulation |
| P | Post-route, including power from simulated activity of the routed netlist |
| M | Measured on the GPU |
| D | Derived here from the values named in the row |

**Conventions.** Operations = 2 x MACs = 5,735,680 per image. Batch-1 latency = first pixel to logits. Batch-1 energy = power x latency. Streaming energy = power x interval.
All FPGA power is out of context, chip only, at 25 C ambient; GPU power is the whole board.

## E1 Model and training

| Item | Value | Source |
| --- | --- | --- |
| Layers | Conv 16, 32, 64 (3x3, padding 1), each with BatchNorm, ReLU, 2x2 max-pooling; FC 1024-64-10; no bias | `configs/model.yaml` |
| FP32 training | 100 epochs, SGD, learning rate 0.01, momentum 0.9, weight decay 5e-4, cosine, batch 64, seed 42 | `configs/train.yaml` |
| W4A4 training | 30 epochs of quantization-aware training, learning rate 0.001, otherwise the same | `configs/qat.yaml` |
| Epoch used | FP32 89, W4A4 30 | `results/seed42-v1/originals/*/test.json` |

Top-1 accuracy on the 10,000 test images (M):

| Model | Setting | Accuracy | Source |
| --- | --- | ---: | --- |
| FP32 | CUDA, CPU, T4 at batch 1 and 64 | 83.74% | `results/seed42-v1/`, `results/gpu/nvml/results.json` |
| W4A4 Brevitas | Original CUDA test, batch 64 | 81.53% | `results/seed42-v1/originals/w4a4/test.json` |
| W4A4 Brevitas | T4, batch 1 / 64 | 81.63% / 81.53% | `results/gpu/nvml/results.json` |
| W4A4 Brevitas | CPU | 81.57% | `results/seed42-v1/w4a4-cpu-test.json` |
| W4A4 Brevitas | In the integer comparison | 81.54% | `results/seed42-v1/integer-test.json` |
| **W4A4 integer model** | Reference of all hardware; 9,978 of 10,000 predictions equal Brevitas | **81.62%** | `results/seed42-v1/integer-test.json` |

The pipeline RTL (12) was simulated on all 10,000 test images: 81.62%, all logits equal the integer reference (`experiments/12-pipeline-rtl/results/pipeline/accuracy.json`). The accuracy of the other FPGA designs is the integer model's. Images compared are in E10.

## E2 Quantization

| Tensor | Bits | Range | Scale |
| --- | --- | --- | --- |
| Input | 8, unsigned | 0..255 | 1/255 |
| Weights | 4, signed, narrow | -7..7 | Per tensor, maximum magnitude / 7 |
| Activations | 4, unsigned | 0..15 | Per tensor, learned maximum / 15 |
| Sums, logits | 32 in the reference | Largest sum seen 9,602 (Conv1), bound 28,815 | Integer |

Zero point 0, rounding to nearest even, BatchNorm folded into 15 thresholds per channel. Sources: `configs/model.yaml`, `results/seed42-v1/integer-test.json`.

## E3 Workload (A)

| Layer | MACs | % | Weights | % | Weight bytes, W4 | Outputs before pooling | OI FP32 | OI INT8 | OI INT4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Conv1 | 442,368 | 15.4 | 432 | 0.5 | 216 | 16,384 | 29.10 | 116.41 | 165.81 |
| Conv2 | 1,179,648 | 41.1 | 4,608 | 5.1 | 2,304 | 8,192 | 54.86 | 219.43 | 438.86 |
| Conv3 | 1,179,648 | 41.1 | 18,432 | 20.6 | 9,216 | 4,096 | 27.43 | 109.71 | 219.43 |
| FC1 | 65,536 | 2.3 | 65,536 | 73.1 | 32,768 | 64 | 0.49 | 1.97 | 3.93 |
| FC2 | 640 | 0.0 | 640 | 0.7 | 320 | 10 | 0.45 | 1.72 | 3.27 |
| **Total** | **2,867,840** | | **89,648** | | **44,824** | | | | |

OI = operational intensity in operations per byte, from `analysis/roofline.py`. T4 roofline: 8.1 / 130 / 260 TOPS for FP32 / INT8 / INT4, 320 GB/s, ridges at 25 / 406 / 812 op/B.

## E4 GPU, Tesla T4 (M)

`results/gpu/nvml/results.json`; energy counter of NVML, idle 27.75 W, maximum clock 1,590 MHz. W4A4 is simulated in floating point, not a 4-bit kernel.

| | FP32, b1 | FP32, b64 | W4A4, b1 | W4A4, b64 |
| --- | ---: | ---: | ---: | ---: |
| Latency per image, mean / median (ms) | 0.5614 / 0.5333 | 0.01180 / 0.01125 | 10.253 / 10.012 | 0.16055 / 0.15783 |
| Latency per batch, mean (ms) | 0.5614 | 0.7551 | 10.253 | 10.275 |
| Images/s, mean | 1,627 | 77,853 | 96.9 | 6,157 |
| Board power, mean (W) | 28.65 | 51.62 | 30.81 | 34.70 |
| Power x mean latency (mJ/image) (D) | **16.09** | **0.609** | **315.9** | **5.570** |
| **Energy of the measured window (mJ/image)** (used in the paper) | **17.81** | **0.673** | **318.3** | **5.643** |
| GOPS/W, power x latency / window | 0.357 / 0.322 | 9.42 / 8.53 | 0.0182 / 0.0180 | 1.03 / 1.02 |
| Mean clock (MHz) | 585 | 1,490 | 585 | 585 |
| GPU busy time | 29% | 38% | 19% | 28% |
| Peak memory (MiB) | 131.9 | 142.2 | 132.6 | 148.7 |
| Conv share of layer time, limit | 16.8%, 1.20x | 19.3%, 1.24x | 37.7%, 1.61x | 38.4%, 1.62x |
| Conv + FC share, limit | 26.3%, 1.36x | 28.6%, 1.40x | 62.9%, 2.69x | 63.3%, 2.72x |

Layer times come from a separate pass with hooks, which add overhead. Busy time is not the occupancy of the execution units, which was not measured.

## E5 First Timeloop study, 8x8 array (A)

`results/timeloop/summary.csv`. Conv1 uses 4-bit inputs here.

| Layer | WS cycles | OS cycles | WS energy/MAC | OS energy/MAC |
| --- | ---: | ---: | ---: | ---: |
| Conv1 | 18,432 | 6,912 | 3.878 | 3.363 |
| Conv2 | 18,432 | 18,432 | 1.777 | 1.770 |
| Conv3 | 18,432 | 18,432 | 2.233 | 2.124 |
| FC1 | 4,352 | 8,192 | 54.02 | 53.51 |
| FC2 | 45 | 128 | 59.96 | 59.10 |
| **Total** | **59,693** | **52,096** | | |

Input precision of Conv1:

| Case | OS | WS | Level |
| --- | ---: | ---: | --- |
| Model above: pixels as 4-bit words, one MAC per PE and cycle | 6,912 | 18,432 | A |
| Baseline RTL: 8-bit x 4-bit multiplier (`rtl/pe.sv`, `ACT_WIDTH = 8`) | 6,912 = 27 x 2 x 128 issue cycles (R) | 18,432 (D): 3 channels x 8 outputs = 24 PEs | R, D |
| 4-bit multipliers, two passes | 13,824 | at least 18,432 (D): 3 channels x 2 halves x 8 outputs = 48 PEs at most | A, D |

RTL issue cycles by layer (`rtl/controller.sv`): 6,912 + 18,432 + 18,432 + 8,192 + 128 = 52,096. With drain (28,746) and clear and flush (132): 80,974 (`rtl/README.md`). Utilization 2,867,840 / (64 x 80,974) =
55.3%. OS stays faster in both 8-bit cases; the two-pass totals are 59,008 (OS) and at least 59,693 (WS) with the FC mappings above. 8-bit pixels double the input traffic of Conv1, which the energy does not include.

Total energy: WS 10.02 M, OS 9.62 M, 4.0% lower. Energy is in relative units, not joules; the WS/OS energy difference is within the uncertainty of the coefficients. Architecture sweep with 8-bit pixels (two passes in Conv1):
55,104 cycles for the 8x8 reference; weights on chip leave cycles unchanged and give 0.34x energy-delay product (`results/timeloop/experiments/arch_sweep/summary.md`).

## E6 Experiments 00-13

Modeled steps assume 100 MHz. Images/s = clock / interval.

| # | Question | Level | Interval | Latency | DSP | LUT | BRAM36 | What became of it | Source |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 00 | Generic 8x8 baseline | R, P | 80,974 compute; 84,048 with loading (D) | 84,047 (D) | 0 | 10,679 | 15.5 | Built; reference | `results/rtl/gating0/results.json`, `V2:rtl_v2/README.md` |
| 01 | Real memory shapes and one 128-bit port | A | 54,848 | | | | | Constraints of the later steps | Sum of `e01/results/timeloop/*/*/timeloop-mapper.stats.txt` |
| 02 | Dataflow, array, tiling; Conv1-3 only | A | OS 32x32: 4,032; RS 48x32: 4,608 | | 1,024 / 1,536 | | | OS for Conv1, RS for Conv2-3 in 04-10 | `e02/results/results.csv` |
| 03 | Weights, pooling and FC on chip | A | Batch 1: 5,083 / 4,295 / 4,099 (4 / 16 / 64 banks); batch 4: 3,461 / 3,241 / 3,233 | | 1,024 | | | Weights on chip built; batching not. 126 of 135 searches gave a mapping | `e03/results/results.csv` |
| 04 | One array per layer | A | 1,728 | 5,060 | 2,304 | | | Built in 12 with other shapes | `e04/results/pipeline.csv` |
| 05 | Four weights x one activation per DSP | A | 432 | 1,460 | 2,112 | | | Rejected: does not fit the DSP48E2 (shown in 08) | `e05/results/pipeline.csv` |
| 06 | Start on rows, not images | A | 864 | 2,660 -> 1,358 | 1,088 | | | In 12 for Conv1-Conv2 only; Conv3 waits for the image | `e06/results/latency.csv` |
| 07 | Several arrays per stage | A | 384 | | 2,368 | | | Conv1 has 4 copies in 12; shared memory ports not checked | `e07/results/replicas.csv` |
| 08 | Two weights x two activations per DSP | A | 384 | | 2,368 | 110,475 (thresholds, unpacking) | 269 | Built, with a chain of 9; centred variant (91,595 LUT) unused | `e08/results/pipeline.csv` |
| 09 | Fixed weights in LUTs | S, A | 128 | | 2,496 | 182,724 | 314 | Built with 4 + 1 copies at 256 cycles; FC in LUTs | `e09/results/split.csv`, `blocks.csv` |
| 10 | Line buffers | A | 128 | 2,050 -> 648 -> 1,160 | 2,496 | 182,724 | 88 -> 80 -> 42 | Row ring built; lock-step weights not | `e10/results/summary.csv` |
| 11 | Layer-reused array, RTL V2 | R, P | 1,078 | 1,584 | 1,152 | 32,966 | 72 | Built | E10 |
| 12 | Layer pipeline | R, P | 256 | 640 | 1,152 | 153,733 | 14.5 | Built; power provisional (I1) | E10 |
| 13 | FINN | R, P | 3,142 / 1,157 | 6,822 / 2,231 | 255 / 770 | 24,690 / 59,178 | 17.5 / 11 | Built (`v2_resources` / `v2_throughput_optimized`) | E9, E10 |

LUTs per MAC per cycle (S, `e09/results/blocks.csv`): generic 4-bit 35.1, generic 8-bit 44.4, fixed weights Conv1 12.4, Conv2 6.2, Conv3 6.3.
Alternatives of 09: DSP only 384 cycles, 74,169 LUT; generic LUT MACs 209 cycles, 216,982 LUT; both 123 cycles, 212,730 LUT.
Why 12 runs at 256 cycles and not 128: DSP and LUT use, and the 16 GB memory of the build machine (`e12/README.md`).

## E7 RTL V2 exploration (A, last rows R and P)

`results/timeloop/explore/report.md`, `status.csv`, `calibration.md`.

| Stage | Designs |
| --- | ---: |
| Evaluated | 3,182,190 |
| Fit the device | 2,429,823 |
| Within 70% LUT, 50% FF, 80% BRAM and DSP | 2,128,425 |
| Pareto-optimal | 120 |

Score = time x energy^0.25 x area^0.5; 400 random draws of LUT cost, pipeline latency and clock loss.

| Dataflow | Wins | Best design, worse than overall best (nominal) |
| --- | ---: | ---: |
| OS | 88.0% | 0% |
| WS | 11.8% | 19% |
| RS | 0.2% | 30% |
| IS | 0.0% | 56% |

| Role | Design | Cycles A | LUT/FF/BRAM/DSP % | Banks | Expected loss | Timeloop runs done: pinned (of 5), free (of 3) |
| --- | --- | ---: | --- | ---: | ---: | --- |
| Candidate, **built** | OS 16x8x36 | 1,066 | 26/17/13/46 | 30 | 13.6% | 5, 3 |
| Candidate | OS 32x8x27 | 710 | 40/28/13/69 | 40 | 14.2% | 5, 3 |
| Candidate | WS 128x1x48 | 910 | 40/18/23/61 | 8 | 26.7% | 5, 3 |
| Challenger | IS 64x1x72 | 1,419 | 35/13/12/46 | 12 | 81.9% | 5, 3 |
| Challenger | RS 24x8x24 | 1,346 | 31/14/12/46 | 10 | 42.1% | 5, 3 |
| Extra | RS 48x8x12 | 1,038 | 50/15/10/46 | 10 | 53.8% | 1, 0 |
| Extra | WS 128x1x36 | 1,039 | 38/15/22/46 | 8 | 28.2% | 1, 0 |
| Extra | IS 128x1x48 | 903 | 65/17/13/61 | 20 | 85.7% | 1, 0 |

**43 of 64 runs finished.** The five designs of the selection are complete; the 21 missing runs belong to the three extras.

| OS 16x8x36 | Modeled | Built | Built / modeled |
| --- | ---: | ---: | ---: |
| Compute cycles | 1,066 | 1,070 (R) | 1.00 |
| LUT | 71,228 | 32,966 (P) | 0.46 |
| FF | 90,812 | 28,765 (P) | 0.32 |
| BRAM36 | 117 | 72 (P) | 0.62 |
| DSP | 1,152 | 1,152 (P) | 1.00 |

Bounds: no static mapping with 4,608 multipliers takes fewer than 769 cycles; free Timeloop mappings save none. Multiplier type, nominal score against the DSP cascade: products unpacked
in LUTs 17% worse, LUT multipliers 71% worse. With the corrected costs of `calibration.md`, 16x8x36 and 32x8x27 are a near tie; 32x8x27 was simulated but never routed.

## E8 Architectural optimizations and ablations

| Track | Idea | State | Evidence |
| --- | --- | --- | --- |
| A | Zero gating of the accumulator | Built on the baseline; saves no power | Ablation below (P) |
| C | Four W4A4 products per DSP48E2, sums in the cascade | Built in RTL V2 and experiment 12 | Bit-exact (R); ablation below (P) |
| - | Weights wired into LUTs | Built in experiment 12: Conv1, Conv2, FC2 | E6 row 09 (S), standalone copies (P) below |
| - | Binary-search thresholds: 4 compares, not 15 | Built in RTL V2 | `V2:rtl_v2/README.md` |
| - | Row ring between stages | Built in experiment 12, Conv1 to Conv2 | `e12/rtl/pipeline.sv` |

**Track A** (P, 100 MHz; `results/rtl/gating0/results.json`, `results/rtl/gating1/results.json`; 16 images)

| | Off | On | Change |
| --- | ---: | ---: | ---: |
| Accumulator updates per image | 2,867,840 | 1,554,645 | -45.8% |
| Cycles, compute only | 80,974 | 80,974 | 0% |
| LUT / FF | 10,679 / 9,474 | 13,065 / 9,473 | +22.3% / 0% |
| WNS (ns) | +0.850 | +0.766 | |
| Power, total / dynamic (W) | 0.723 / 0.102 | 0.736 / 0.115 | +1.8% / +12.7% |
| Energy, compute only (uJ) | 585.4 | 596.0 | +1.8% |

Neither RTL V2 nor the pipeline gates zeros: the `GATE` parameter of `pe_group` is 0 and never set. The pipeline removes constant zero weights in synthesis, which is not activation gating.

**Track C.** Packing: (w0 + w1 2^22)(a0 + a1 2^11); fields of 11 bits; nine products of at most 105 give 945, below the limit of 1,023. Without packing the 4,608 multipliers
of RTL V2 would need 4,608 DSPs, 183% of the device (D).

<!-- Pending V1_* table replaced with the finished ablation by Claude Opus 5.5 (claude-opus-5-5). Prompt: "add DSP ablation yes and yes add Ablation with sub-sections". -->
Ablation (P, one `pe_group` of RTL V2: four PEs, 144 multipliers, cascades of nine; post-route out of context at 4 ns; `experiments/11-rtl-v2/README.md`,
`results/synthesis/P_packing_on`, `P_packing_off`; implementation `f9104b3` on `rtl-v2-accelerator`)

| | Off | On | Change |
| --- | ---: | ---: | ---: |
| Products per DSP | 1 | 4 | |
| DSP48E2 (in a cascade) | 144 (128) | 36 (32) | -75% |
| LUT, whole block / PEs only | 768 / 320 | 824 / 392 | +56 / +72 |
| FF | 1,439 | 1,423 | -1.1% |
| WNS / WHS (ns) | +1.341 / +0.047 | +1.106 / +0.039 | |
| Latency (cycles) | 17 | 17 | 0 |
| Dynamic power, of which DSPs (W) | 0.173 / 0.110 | 0.083 / 0.024 | -52% / -78% |

Block-level only: power and slack do not scale to the whole accelerator; the DSP count does.

**Fixed-weight copies alone** (P, 250 MHz, `e12/results/conv1`, `conv2`)

| | LUT | FF | DSP | WNS (ns) | Synthesis LUT in 09 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Conv1 copy | 5,321 | 7,200 | 0 | +2.105 | 5,344 |
| Conv2 copy | 28,342 | 42,051 | 0 | +2.262 | 28,466 |

## E9 FINN folding

`results/finn/<config>/inputs/folding.json`, `analytical_estimate/estimate_layer_cycles.json` (A), `post_implementation/utilization_hierarchical.rpt` (P). LUT, FF, BRAM and DSP
include the weight streamer.

| Layer | `v2_resources` PE x SIMD | Cycles A | LUT | FF | BRAM36 | DSP | `v2_throughput_optimized` PE x SIMD | Cycles A | LUT | FF | BRAM36 | DSP |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Conv1 | 16 x 9 | 3,072 | 3,110 | 6,442 | 0 | 54 | 16 x 27 | 1,024 | 8,336 | 13,106 | 0 | 162 |
| Conv2 | 8 x 48 | 3,072 | 7,287 | 13,160 | 0 | 96 | 8 x 144 | 1,024 | 21,489 | 44,817 | 0 | 288 |
| Conv3 | 4 x 96 | 3,072 | 8,254 | 13,473 | 0 | 96 | 32 x 32 | 1,152 | 19,524 | 31,684 | 0 | 256 |
| FC1 | 4 x 8 | 2,048 | 760 | 1,041 | 7.5 | 8 | 8 x 16 | 512 | 2,397 | 3,686 | 7.5 | 32 |
| FC2 | 1 x 1 | 640 | 91 | 140 | 0.5 | 1 | 2 x 32 | 10 | 1,347 | 2,107 | 0 | 32 |
| Other (D) | | | 5,188 | 8,177 | 9.5 | 0 | | 1,158 | 6,085 | 11,635 | 3.5 | 0 |
| **Total** | | | **24,690** | **42,433** | **17.5** | **255** | | | **59,178** | **107,035** | **11** | **770** |

BRAM of the other units: `v2_resources` FIFOs 6, thresholds 3.5; `v2_throughput_optimized` thresholds 3.5. Cycles x PE x SIMD equals the MACs of every layer.

| | `v2_resources` | `v2_throughput_optimized` |
| --- | ---: | ---: |
| Interval: estimate (A) / simulated (R) | 3,072 / 3,142 | 1,158 / 1,157 |
| LUT: FINN estimate (A) / routed (P) | 7,453 / 24,690 | 8,405 / 59,178 |
| DSP: FINN estimate (A) / routed (P) | 237 / 255 | 716 / 770 |
| Limited by | Conv1-3 matrix units | Conv1 window generator, one padded pixel per cycle |

## E10 Implementation results

xczu9eg-ffvb1156-2-e, Vivado 2026.2, out of context. RTL V2, the pipeline and both FINN designs report 0 routing errors.

| | Baseline 00 | RTL V2, 11 | Pipeline, 12 | FINN `v2_resources` | FINN `v2_throughput_optimized` |
| --- | ---: | ---: | ---: | ---: | ---: |
| Clock (MHz) | 100 | 250 | 250 | 250 | 333.3 |
| WNS / WHS (ns) | +0.850 / +0.042 | +0.107 / +0.019 | +0.022 / +0.039 | +0.633 / +0.004 | +0.409 / +0.007 |
| Fmax estimate, 1 / (period - WNS) (D, MHz) | 109 | 257 | 251 | 297 | 386 |
| Interval (cycles, R) | 84,048 (D) | 1,078 | 256 | 3,142 | 1,157 |
| Latency (cycles, R) | 84,047 (D) | 1,584 | 640 | 6,822 | 2,231 |
| LUT | 10,679 (3.90%) | 32,966 (12.03%) | 153,733 (56.09%) | 24,690 (9.01%) | 59,178 (21.59%) |
| FF | 9,474 (1.73%) | 28,765 (5.25%) | 124,777 (22.76%) | 42,433 (7.74%) | 107,035 (19.53%) |
| BRAM36 | 15.5 (1.70%) | 72 (7.89%) | 14.5 (1.59%) | 17.5 (1.92%) | 11 (1.21%) |
| DSP | 0 | 1,152 (45.71%) | 1,152 (45.71%) | 255 (10.12%) | 770 (30.56%) |
| Power, total (W) | 0.723 | 3.192 | 9.118 * | 2.976 | 7.406 |
| Dynamic / static (W) | 0.102 / 0.621 | 2.557 / 0.636 | 8.442 / 0.676 * | 2.342 / 0.634 | 6.743 / 0.663 |
| Clocks / signals / logic (W) | | 0.395 / 0.556 / 0.489 | 0.910 / 2.803 / 2.168 * | 0.430 / 0.584 / 0.760 | 1.259 / 1.736 / 2.122 |
| BRAM / DSP (W) | | 0.385 / 0.733 | 0.082 / 2.480 * | 0.055 / 0.513 | 0.072 / 1.554 |
| Nets with activity | 98.6% | 98.6% | 98.7% | 99.7% | 94.8% |
| Images correct in RTL simulation | 16 | 16 | 10,000 | 2 | 2 |
| Images correct in the routed netlist | | 3 | 10, after 6 false pulses | 7 | 8 |
| Source | `results/rtl/gating0/` | `e11/results/rtl_v2/` | `e12/results/pipeline/` | `results/finn/v2_resources/` | `results/finn/v2_throughput_optimized/` |

\* Provisional (I1). Two separate findings:

- **False outputs.** Six `valid_o` pulses at cycles 1-6 after reset, a start-up bug of the routed design that was not fixed. The power window is cycles 1,055-1,567 (4,220-6,268 ns), so it does not
  contain them, and images 0-9 are correct (`e12/README.md`, `power_sim.txt`).
- **Activity conversion.** `e12/vcd2saif.py` takes bus ranges from the VCD, but XSim renumbers buses to start at bit 0. Bits of buses that start elsewhere can get the activity of other bits.
  `finn/flow/vcd2saif.py` on `rtl-v2-accelerator` corrects this since `2acbf7a`; the pipeline's power report is older. 98.7% matched nets do not exclude wrong assignments. For FINN
  `v2_throughput_optimized` the correction raised matched nets from 92.2% to 94.8% and changed the power from 7.416 to 7.406 W (`V2:finn/README.md`), which cannot be transferred to this design.
  The netlist and VCD of the pipeline are not in the repository, so the effect is **unresolved**.

FINN `v2_throughput_optimized`: Vivado assumed default activity for 12,952 nets of the weight memories; with these static the power is 7.22 W, so 7.41 W is probably up to 2.6% too high
(`V2:finn/README.md`).

Routed images: RTL V2 `V2:rtl_v2/README.md` (stated there; no log is retained), pipeline `power_sim.txt`, FINN `netsim.txt`.

Longest paths: RTL V2 weight address register to weight BRAM, 97.8% routing; pipeline Conv2 output to Conv3 buffer, 3.88 ns, 98.0% routing (`critical_paths.rpt` of each design).

Pipeline by stage (P, `utilization_hierarchy.rpt`, `power_hierarchy.rpt`):

| Stage | LUT | FF | DSP | BRAM36 | Dynamic power (W) * |
| --- | ---: | ---: | ---: | ---: | ---: |
| Conv1 | 38,916 | 32,270 | 0 | 0 | 1.499 |
| Conv2 | 44,030 | 47,737 | 0 | 0 | 1.453 |
| Conv3 | 49,325 | 30,933 | 1,152 | 0 | 4.935 |
| FC1, FC2 | 21,456 | 13,639 | 0 | 14.5 | 0.435 |

## E11 Memory hierarchy and data movement

Core designs. Bandwidths are **analytical**. RTL V2 with its memory interface is in E13. No design ran with a processor system or DDR.

| | Baseline 00 | RTL V2, 11 | Pipeline, 12 | FINN `v2_resources` | FINN `v2_throughput_optimized` |
| --- | --- | --- | --- | --- | --- |
| Weights | Memory of 11,254 x 32 bits | 57 BRAM36 | Conv1, Conv2, FC2 wired; Conv3 constants in logic; FC1 14.5 BRAM36 | Conv1-3 LUTRAM; FC1 7.5, FC2 0.5 BRAM36 | Conv1 registers (one word); Conv2, Conv3, FC2 LUTRAM; FC1 7.5 BRAM36 |
| Features | 2 pages x 8 banks of 512 bytes | 30 banks, 15 BRAM36 | Ring of 4 pixel rows, ring of 4 Conv1 rows, two Conv2 images, 2 FC words: 24,064 bits (D) | FIFOs, window buffers | FIFOs, window buffers |
| Peak weight read (bits/cycle) | 32 | 4,096 | Conv3 9,216 + FC1 1,024 = 10,240 | 576 + 1,536 + 1,536 + 128 + 4 = 3,780 | 4,608 + 4,096 + 512 + 256 = 9,472, Conv1 constant |
| Peak feature read (bits/cycle) | 64 | 30 x 16 = 480 | not totalled | not totalled | not totalled |
| Input port (bits/cycle) | 8 | 48 | 96 | 24 | 24 |
| Input port peak (GB/s, D) | 0.10 | 1.50 | 3.00 | 0.75 | 1.00 |
| Payload = 3,072 bytes x images/s (GB/s, D) | 0.004 | 0.712 | 3.000 | 0.244 | 0.885 |
| Share of one 128-bit port at the design clock (D) | 0.2% | 17.8% | 75.0% | 6.1% | 16.6% |
| Input can stall | loads before start | yes, valid/ready | **no**, fixed schedule without ready | yes, AXI stream | yes, AXI stream |
| Transferred, with the packing of the memory interface (GB/s) | | 0.950 (R, E13) | 3.000 (D; experiment 14 packs the pixels without padding, block design validated only) | no interface | no interface |

Not measured for any design: on-chip accesses per image and the energy of data movement.

Sources: port and memory declarations in `rtl/README.md`, `rtl_v2/accelerator.sv`, `rtl_v2/feature_memory.sv`, `e12/rtl/pipeline_top.sv`, `e12/rtl/pipeline.sv`; E9 for FINN (weight bits = 4 x PE x SIMD, checked against
`results/finn/v2_throughput_optimized/post_implementation/weights.txt`). Device limits: up to 128 bits per AXI port, 333 MHz, 19.2 GB/s DDR4 peak (`docs/zu9eg/README.md`).

## E12 Final comparison (D from E4 and E10)

| Design | Latency (us) | Images/s | Batch-1 energy (uJ) | Streaming energy (uJ) | GOPS/W, batch 1 / streaming |
| --- | ---: | ---: | ---: | ---: | ---: |
| GPU FP32, batch 1 | 533 | 1,627 | 17,810 | | 0.322 |
| GPU FP32, batch 64 | 720 per batch, 11.2 per image | 77,853 | | 673 per image | 8.53 |
| GPU W4A4, batch 1 | 10,012 | 96.9 | 318,336 | | 0.0180 |
| GPU W4A4, batch 64 | 10,101 per batch, 158 per image | 6,157 | | 5,643 per image | 1.02 |
| Baseline, with loading | 840.5 | 1,190 | 607.7 | 607.7 | 9.4 / 9.4 |
| RTL V2 | 6.336 | 231,911 | 20.22 | 13.76 | 283.6 / 416.7 |
| Pipeline * | 2.560 | 976,563 | 23.34 | 9.34 | 245.7 / 614.3 |
| FINN `v2_resources` | 27.288 | 79,567 | 81.21 | 37.40 | 70.6 / 153.4 |
| FINN `v2_throughput_optimized` | 6.693 | 288,101 | 49.57 | 25.71 | 115.7 / 223.1 |

Ratios that hold: pipeline / RTL V2 4.21x images/s with 4.66x LUT and equal DSP; pipeline / FINN throughput 3.39x images/s; FINN throughput / RTL V2 1.24x images/s, 1.80x LUT, 0.67x DSP and 1.87x streaming
energy. The energy order depends on the use: RTL V2 leads at batch 1, the pipeline when streaming (provisional). Batch-1 energy uses the power of the streaming run, because no design was measured with single images.

GPU rows: median latency and energy of the measured window. Computation only, the baseline takes 80,974 cycles, 810 us and 585 uJ.

## E13 RTL V2 with its memory interface

`results/rtl_v2_axi/results.json` (P), `simulation.json` (R), `4ns/netlist_simulation.json`; code at `dca2e67` on `rtl-v2-accelerator`, `rtl_v2/axi/`. The core RTL is unchanged. Not part of the core-only
comparison.

| | Core only | With interface | Change (D) |
| --- | ---: | ---: | ---: |
| LUT / FF | 32,966 / 28,765 | 34,922 / 31,859 | +5.9% / +10.8% |
| BRAM36 / DSP | 72 / 1,152 | 76 / 1,152 | +4 / 0 |
| WNS / WHS (ns) | +0.107 / +0.019 | +0.162 / +0.023 | separate placements, not a gain |
| Interval (cycles) | 1,078 | 1,078 | 0 |
| Batch-1 latency (us) | 6.336, first pixel to logits | 6.808, first read address to last write response | different boundaries |
| Power, total / dynamic (W) | 3.192 / 2.557 | 3.256 / 2.620 | DMA 0.031, adapter and FIFOs 0.016 |
| Streaming energy (uJ) | 13.76 | 14.04 | |
| Images correct in the routed netlist | 3 | 6 | |

| Simulated case | Interval (cycles) | Images/s (D) |
| --- | ---: | ---: |
| 16 images; also with random stalls | 1,078 | 231,911 |
| Next image only after the previous result | 1,587 | 157,530 |
| Network loaded for every image (3 images) | 31,424 | 7,956 |
| 75, 60, 50 / 45 / 40 / 25% of the beats | 1,078 / 1,138 / 1,280 / 2,048 | |
| Memory latency 100, 200, 400 / 800 cycles | 1,078 / 1,142 | |

- One image: payload 3,072 bytes, transferred 512 beats = 4,096 bytes, so 0.95 GB/s of the 2 GB/s of the 64-bit port (47.5%). At 50% the core already waits 71 cycles in 7 images, without a longer interval.
- Network: 29,838 beats = 238.7 kB, about 5.3 times the 44.8 kB of packed weights: thresholds, padding of the memory layout, and 72-bit words sent in 128 bits. The factor of 29 between the resident
  and the reload case holds for this format only. It is not comparable with the analytical 17.7 times of Sec. 2.1.2.
- The memory is a model with a set rate, latency and stalls, not a DDR4 controller. No board run. Power excludes memory, controller and processor.

## E14 Memory interface of the pipeline (experiment 14)

`experiments/14-memory-interface/`: DDR, HP0 port (128 bits), AXI DMA, FIFOs, pipeline of experiment 12. The block design is validated (`results/bd.txt`, clock 250.0 MHz). It needs
3,072 bytes per 256 cycles = 3.0 GB/s of a theoretical 4.0 GB/s.

The system is simulated (R, `results/sim.txt`): AMD's DMA, FIFOs and processor-system model, with `tb/pipeline_standin.sv` in place of the pipeline. 16 of 16 images, 256.0 cycles
between images, no underrun. The stand-in returns the expected logits, so this verifies the data path, not the pipeline in the system. No routed result exists.
