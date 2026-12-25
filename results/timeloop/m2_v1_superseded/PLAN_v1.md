# Milestone 2: FPGA-derived architecture exploration

Goal: select an accelerator architecture whose array shape, parallelism, memory system and dataflow follow
from the XCZU9EG and the TinyCNV workload, not from conventional square arrays.

Scope: analytical modelling, Timeloop v3.0.3 with a relative ERT, analysis and selection. RTL changes,
calibration against the RTL, Vivado runs and FINN are out of scope. Milestone 1 results stay unchanged.

Labels: **V** verified source, **D** derived arithmetic, **E** estimate, **A** assumption.

## 1. Constraints

### Device: `xczu9eg-ffvb1156-2-e`, 100 MHz target

| Resource | Capacity (V, DS891 Table 3) | Preferred budget (A) | Consequence for the search |
| --- | ---: | ---: | --- |
| CLB LUTs | 274,080 | 35% = 95,928 | Binding resource when multipliers use LUTs |
| CLB flip-flops | 548,160 | 35% = 191,856 | Limits psum slots only on large arrays |
| 36 Kb block RAM | 912 (32.1 Mb), no UltraRAM | 25% = 228 | Capacity is ample; ports, banking and routing matter |
| Distributed RAM | 8.8 Mb | within the LUT budget | Option for shallow, wide weight and threshold stores |
| DSP slices | 2,520 | 25% = 630 | Unused so far; can replace LUT multipliers |

Budgets and the 80% Conv2/Conv3 utilization target are preferences. Device capacities are hard limits.

### Workload (D, from the course layer shapes and the H01 bounds)

| Layer | C -> M | Output P x Q | C x R x S | MACs | Weights (4 b) | Input bits | Outputs | Psum bits |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Conv1 | 3 -> 16 | 32 x 32 | 27 | 442,368 | 432 | 8 | 16,384 | 17 |
| Conv2 | 16 -> 32 | 16 x 16 | 144 | 1,179,648 | 4,608 | 4 | 8,192 | 15 |
| Conv3 | 32 -> 64 | 8 x 8 | 288 | 1,179,648 | 18,432 | 4 | 4,096 | 16 |
| FC1 | 1024 -> 64 | 1 | 1,024 | 65,536 | 65,536 | 4 | 64 | 18 |
| FC2 | 64 -> 10 | 1 | 64 | 640 | 640 | 4 | 10 | 14 |

- **Rows (M).** The smallest convolution M is 16, so 16 rows are fully used without folding.
- **Columns (P, Q).** Feature maps are 8, 16 and 32 wide; column counts that do not divide them leave PEs idle.
- **Lanes (C, R, S).** Convolution reductions are 2^a x 3^b, so 3 or 9 lanes fit the kernels; 4 or 8 fit C in
  Conv2, Conv3 and FC1.
- **Weight port.** At batch 1, FC1 uses each weight once: at least 262,144 / port-bits cycles.
- **Drain.** 28,746 outputs per image leave the array whatever its size, so the drain must scale with it.
- **Weights** total 358,592 bits and stay resident on chip.

## 2. Findings from the paused sweep

The first pass screened 1,151,920 configurations and shortlisted ten. Statistics exist for 39 of the 62
planned Timeloop searches. In the three candidates summarized so far, network cycles agree with the analytical model
within 0.3%. That checks the arithmetic, but the spatial factors are pinned to the model's own mapping, so it is
not independent evidence. Reviewing the screen exposed these gaps:

| ID | Gap | Evidence | Resolution |
| --- | --- | --- | --- |
| G1 | The shortlist depends on unverified LUT estimates | With PE LUTs x1.5, the winner changes in all five budgets tested (12, 20, 25, 30, 35%) | Shortlist under perturbed costs (S2) |
| G2 | No knee exists inside the budget | LUTs x cycles is 190-206 M for every shortlisted point from 8% to 33% LUT | Explicit selection rule (section 6) |
| G3 | DSPs are ignored | The model fixes `dsp=0`; PEs are 61-80% of LUTs in the non-reference candidates | Add multiplier implementation as a parameter (S1) |
| G4 | Banking is not checked for feasibility | 3x3-window lanes need 18-32 feature banks; 18, 24 and 30 need non-power-of-two addressing | Banking gate and cost (S1) |
| G5 | Dataflow is fixed to OS before screening | WS is planned on two OS-selected arrays, and its drain is charged as zero | Screen WS analytically; charge its drain (S1) |
| G6 | Weight ports are extreme | Five of the eight non-reference candidates use 2,048 bits. On `r16x8l9crs`, 1,024 bits costs 3.7% cycles and 512 bits 11% | Port-width interaction runs (E3) |
| G7 | No timing or fan-out proxy | Latency assumes 100 MHz at every size | Report fan-out, mux inputs and bank count; use as tie-breakers |
| G8 | Results may not match their inputs | `r16x8l9crs/os/conv2` and `r32x16l4c/ws/conv2` predate the last configuration generation | Input hashes; rerun both (S3) |
| G9 | Raw results are not retained | `.gitignore` excludes `runs/` | Track statistics, mappings and logs (S3) |
| G10 | `active_pes` is wrong for window lanes | Reports 480 active PEs on a 128-PE array | Fix with a test; cycles do not use it (S1) |

## 3. Search space

| Parameter | Values | Basis |
| --- | --- | --- |
| Rows | 4, 6, 8, 10, 12, 16, 20, 24, 32, 48, 64 | Divisors of M, plus misfit controls |
| Columns | 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128 | Feature-map widths, plus misfit controls |
| Lanes per PE | 1, 2, 3, 4, 6, 8, 9, 12, 16 | Factors of C x R x S |
| Lane mapping | C only; C/R/S | Simple banking against kernel fit |
| Dataflow | OS, **WS, IS, RS** | Screened together, with equal places in the shortlist |
| Multiplier | LUT, **DSP (1, 2 or 4 products)** | Trades the binding resource for an unused one |
| Psum slots (OS) | 1, 2, 4, 8, 16 | Flip-flops and muxing against weight reuse |
| Weight port | 32 to 2,048 bits, powers of two | Sets the FC1 floor |
| Weight store | BRAM, **LUTRAM** | A 2,048-bit port needs only 176 words of depth |
| Feature banks | **Exact window, or next power of two** | Fewer banks against simple addressing |
| Drain | 1 unit, or 1, 2, 4 per row; overlapped or not | Removes the drain bottleneck |
| Conv1 input | 8-bit lanes, or two 4-bit passes | LUT cost against Conv1 cycles |

Bold entries are new in this pass.

| Dataflow | Rows | Columns | Stays in the PE | Partial sums | DSP packing |
| --- | --- | --- | --- | --- | --- |
| Output stationary (OS) | M (x P) | P x Q | Partial sum | PE slots | 4 products |
| Weight stationary (WS) | M (x P) | C, R, S | Weight | 1,024 words per bank (BRAM) | 2 (shared input) |
| Input stationary (IS) | P x Q | C, R, S | Input | 64 words per bank (LUTRAM) | 2 (shared weight) |
| Row stationary (RS) | R (x C or M) | P (x M) | Kernel row and input window | 32 words per bank (LUTRAM) | 4 products |

FC layers have no pixels to reuse, so WS, IS and RS arrays all place M on rows and C on columns for them. Four
products per DSP (two weights x two inputs) need PE pairs that share inputs and pairs that share weights, which OS
and RS provide. The arithmetic is exact with a sign correction (`dsp_pack4`), and the structure is
the published INT4 packing (AMD WP521; [DSP-Packing](https://arxiv.org/abs/2203.11028)). Its LUT and timing cost is
still an estimate. At four products, 630 DSPs supply 2,520 lanes.

Timeloop optimizes loop order and temporal tiling. Array shape, lanes, ports and spatial assignment are hardware
parameters and are pinned, except in the free-spatial control runs.

## 4. Stages

| ID | Work | Acceptance criteria | Status |
| --- | --- | --- | --- |
| S1 | Extend `fpga_model.py`: DSP multipliers, WS cycles and drain, bank feasibility, LUTRAM weights, `active_pes` fix | Tests cover each change against hand-calculated cases; LUT-only OS cycles of the first shortlist are unchanged; DSP packing is checked | done |
| S2 | Rescreen and select a robust shortlist | Removals are counted by rule; shortlist follows section 5; four candidates per dataflow plus both references | done |
| S3 | Runner: input hashes, timeouts, status file, per-run logs, resume, aggregation and plots from one command | A test shows a completed run skipped, a changed input detected, and a timeout, failure and empty search recorded | done |
| S4 | Run E1-E5 | All runs complete or have a recorded failure; MAC counts match the padded shapes for every run | pending |
| S5 | Pareto and sensitivity analysis, selection, documentation | Tables and plots regenerate from retained results; recommendation follows section 6; `timeloop/README.md` updated | pending |

**S1/S2 evidence.** 17,488,576 configurations were evaluated (OS 10.9 M, WS 2.3 M, IS 2.3 M, RS 2.0 M;
OS has more because it also varies psum slots): 6,665,958 exceed a device capacity and 9,073,415 more miss a preference.
`tests/test_fpga_model.py` checks each dataflow against hand-calculated layers and recovers all four products of a
packed DSP multiplication for all 57,600 combinations of W4 and A4 operands. FC layers use half of the DSPs that are
packed around a shared weight. In trial arrays, Timeloop reproduced the modelled compute cycles of every WS, IS and
RS convolution exactly.

## 5. Experiment matrix

**Shortlist rule (S2).** A scenario is one LUT budget (12, 20, 25, 30, 35%), one cost case (nominal, PE LUTs x0.7,
PE LUTs x1.5, non-PE LUTs x2) and one multiplier family (LUT only, or any), 40 in total. In each, every array shape
is represented by its fastest configuration within the budgets, selected without earlier pruning. Each dataflow
gets four places, filled against its own best results so that a faster dataflow cannot crowd out another: shapes
within 5% of the fastest cover a scenario, and are added greedily by the uncovered scenarios they cover. The
references `ref8x8` and `sq16x16` are added.

| ID | Question | Configurations | Runs |
| --- | --- | --- | ---: |
| E1 | Which design of each dataflow is best on the whole network? | 4 candidates x 4 dataflows and 2 references, 5 layers | 90 |
| E2 | Which dataflow is best on the same array, per layer and overall? | 4 leading arrays x 3 other dataflows x 5 layers | 60 |
| E3 | Do slots, weight port and feature bandwidth interact? | 4 leaders x 3-4 variants x (Conv1-3, FC1) | 52 |
| E4 | Did the mapper converge? | 4 leaders x 5 layers, 8x larger search | 20 |
| E5 | Are the selected mappings reproducible? | 4 leaders x 5 layers in `timeloop-model` | 20 |

E2 runs the best array of every dataflow under the other three, so no dataflow is judged only on an array chosen for
another. It also bounds the gain from switching dataflow per layer. E3 variants are half the weight port, half the
feature bandwidth, both, and for OS double and half the slots, omitting values outside the search space. The leader
of a dataflow is its fastest candidate that stays within 35% LUT with PE LUTs x1.5. If E1 changes a leader, E2-E5
must be regenerated for it.

Loop orders of WS, IS and RS follow from the dataflow and are pinned with the spatial factors; the mapper is free to
choose temporal tiling only for OS. E4 therefore mainly tests OS.

First-pass results are not reused. Its WS searches did not constrain the loop order to be weight stationary and
received the feature bandwidth of the OS mapping.

**Command** (from the repository root; rerun it to resume):

```bash
uv run --locked --extra cpu python timeloop/scripts/run_m2.py
```

**Runtime (E).** Smoke-test searches took 3-100 s, longest on 512-PE convolutions. On this 4-core host, with two
searches of two threads each, expect 2-3 hours; E4 is the least certain part. Each run is stopped after 60 minutes.

**Expansion rule.** If the selected point lies on the edge of a parameter range, or E4 improves cycles by more than 5%,
extend that parameter or search once and rerun only the affected candidates.

## 6. Evaluation and selection

Report for each candidate: per-layer and network cycles, latency at 100 MHz, MAC-weighted utilization, accesses and
bits per cycle at each level, weight and input reuse, relative dynamic energy, estimated LUT/FF/BRAM/DSP, feature
banks, maximum fan-out and drain-mux inputs.

1. **Gate.** Remove points above a device capacity or without a conflict-free banking scheme.
2. **Pareto.** Keep non-dominated points in (cycles, LUT, DSP, energy).
3. **Robustness.** Prefer points that stay within the budgets when PE LUTs are x1.5.
4. **Select** the fastest remaining point. Among points within 5% of its cycles, choose the lowest feature-bank count,
   then the lowest weight-port width, then the lowest energy.
5. **Report** the fastest point that misses a preference beside the selection, with what it would cost.

Sensitivity: scale each energy class by 0.25x and 4x, and sweep the static share of total energy, because latency
matters more as that share grows. State which conclusions change.

Model estimates for the leader of each dataflow, to be confirmed by S4 and S5:

| Leader | MAC lanes | Cycles | Relative energy | LUT % | DSP % | BRAM % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `os16x32l4c` | 2,048 | 2,167 | 2.06 M | 20.6 | 20.3 | 3.4 |
| `rs24x4l12crs` | 1,152 | 3,404 | 1.56 M | 22.1 | 11.4 | 4.5 |
| `is32x4l9crs` | 1,152 | 3,414 | 1.62 M | 21.6 | 22.9 | 4.9 |
| `ws32x4l9crs` | 1,152 | 3,638 | 2.74 M | 17.7 | 22.9 | 10.2 |

OS has the fewest cycles in all 40 screening scenarios; RS and IS use less energy than this OS leader. Several
candidates use the widest weight port (2,048 bits), so the expansion rule may apply.

## 7. Deliverables

- Inputs in `timeloop/{arch,constraints,prob}/m2/`; scripts in `timeloop/scripts/`.
- Screening counts, shortlist, raw statistics, mappings, logs and summaries in `results/timeloop/m2/`.
- Plots: resource-performance Pareto, energy-latency Pareto, utilization heatmap and per-layer cycle breakdown.
- Updated `timeloop/README.md` with the recommendation and its limits.

## 8. Limits of the evidence

- LUT, FF, BRAM and DSP figures are analytical estimates until synthesis.
- ERT energies are relative and dynamic only. They rank designs and are not FPGA power.
- Latency assumes 100 MHz. Achievable frequency needs post-route timing.
- Reads of any window are conflict-free under cyclic banking. The schedule for writing drained outputs into the same
  banks is not modelled.
- Timeloop does not distinguish LUT and DSP multipliers; both use one MAC energy.
- Timeloop v3 does not model the output drain, threshold and pooling units, or bank conflicts. The first is added
  in post-processing and the last is a screening gate.
