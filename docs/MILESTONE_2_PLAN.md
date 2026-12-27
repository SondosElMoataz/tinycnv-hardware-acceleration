# Milestone 2: FPGA-derived architecture exploration

> Derivation of the model and record of the first sweep. The current method and result are in [SWEEP_GUIDE.md](SWEEP_GUIDE.md).

Goal: select an accelerator architecture whose array shape, parallelism, memory system and dataflow follow
from the XCZU9EG and the TinyCNV workload, not from conventional square arrays.

Scope: analytical modelling, Timeloop v3.0.3 with a relative ERT, analysis, and a shortlist of up to three designs for
synthesis. RTL changes, Vivado runs and FINN follow separately. Milestone 1 results stay unchanged.

This is model version 2. Version 1, its inputs and its 23 trial runs are kept in
[`m2_v1_superseded`](../results/timeloop/m2_v1_superseded/README.md) and are not combined with these results.

Labels: **V** verified source, **D** derived arithmetic, **E** estimate, **A** assumption.

## 1. Constraints

### Device: `xczu9eg-ffvb1156-2-e`, 100 MHz target

| Resource | Capacity (V, DS891 Table 3) | Design target (A) | Consequence for the search |
| --- | ---: | ---: | --- |
| CLB LUTs | 274,080 | 35% = 95,928 | Binding resource when multipliers use LUTs |
| CLB flip-flops | 548,160 | 35% = 191,856 | Limits psum slots only on large arrays |
| 36 Kb block RAM | 912 (32.1 Mb), no UltraRAM | 25% = 228 | Capacity is ample; ports, banking and routing matter |
| Distributed RAM | 8.8 Mb | within the LUT budget | Option for shallow, wide weight and threshold stores |
| DSP slices | 2,520 | 25% = 630 | Unused so far; can replace LUT multipliers |

**Hard limits** are the device capacities, including 144,000 LUTs usable as memory. **Design targets** are project
choices. AMD advises reducing utilization above 70-80% (UG1292) and reports harder placement above about 75% average
fabric utilization (UG949). The 35% LUT and FF targets are half of 70%, so an estimate that is wrong by two still
stays inside that advice. The 25% BRAM and DSP targets leave a larger margin because these blocks sit in fixed columns
and add routing distance. The 80% Conv2/Conv3 utilization target rejects arrays that do not fit the feature maps.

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
| Weight port | 32 to 2,048 bits, powers of two (4,096 checked separately) | Sets the FC1 floor |
| Weight store | BRAM, **LUTRAM** | A 2,048-bit port needs only 176 words of depth |
| Feature banks | **Exact window, or next power of two** | Fewer banks against simple addressing |
| Drain | 1 unit, or 1, 2, 4 per row; overlapped or not | Removes the drain bottleneck |
| Conv1 input | 8-bit lanes, or two 4-bit passes | LUT cost against Conv1 cycles |

Bold entries are new since the paused sweep.

| Dataflow | Rows | Columns | Stays in the PE | Partial sums | DSP packing |
| --- | --- | --- | --- | --- | --- |
| Output stationary (OS) | M (x P) | P x Q | Partial sum | PE slots | 4 products |
| Weight stationary (WS) | M (x P) | C, R, S | Weight; line buffer holds two feature rows | 1,024 words per bank (BRAM) | 2 (shared input) |
| Input stationary (IS) | P x Q | C, R, S | Input | 64 words per bank (LUTRAM) | 2 (shared weight) |
| Row-stationary-inspired (RS) | R (x C or M) | P (x M) | Kernel row and input window | 32 words per bank (LUTRAM) | 4 products |

FC layers have no pixels to reuse, so WS, IS and RS arrays all place M on rows and C on columns for them. Four
products per DSP (two weights x two inputs) need PE pairs that share inputs and pairs that share weights, which OS
and RS provide. The arithmetic is exact with a sign correction (`dsp_pack4`), and the structure is
the published INT4 packing (AMD WP521; [DSP-Packing](https://arxiv.org/abs/2203.11028)). Its LUT and timing cost is
still an estimate. At four products, 630 DSPs supply 2,520 lanes.

RS is called **row-stationary-inspired**: each PE slides one kernel row along Q and PE columns sum the rows, as in
Eyeriss, but with `crs` lanes the row is spread over parallel lanes, and FC layers use the WS mapping.

**Search or fixed mapping.** Array shape, lanes, ports and spatial assignment are pinned in every run. For OS, Timeloop
then searches loop order and temporal tiling. For WS, IS and RS the loop order and tiling define the dataflow and are
pinned too, so those runs *evaluate* one mapping: Timeloop independently counts its cycles and accesses, but does not
show that no better mapping exists.

### Energy rules

Model version 2 charges every dataflow by the same rules. The result is a relative proxy for data-movement energy. Its
coefficients come from published ASIC ratios and are not calibrated to the FPGA.

| Event | Charge | Correction to version 1 |
| --- | --- | --- |
| Block-RAM access | Per bit from an 18 Kb macro, for weights, features and WS sums | WS, IS and RS sums were charged as one large memory containing all banks |
| Register or LUTRAM access | Per bit, scaled by the capacity of that small store | IS and RS banks are LUTRAM and now use the rule of the OS slots |
| PE update | One 18-bit add, one read and one write of the PE's sum | The pipeline sums of WS, IS and RS were free |
| Bank accumulation | One read, add and write | The add was missing |
| Wires | Bits x PEs crossed, along the axis that shares the word | IS weights used the wrong axis |
| Finished result | One read, 15 comparisons, wires to the drain unit | OS results left the array for free |
| WS line buffer | Two rows read and shifted per new pixel | WS re-read nine pixels per window from block RAM |

The WS line buffer also costs LUTRAM, window registers and Q + 1 fill cycles per output tile, and reduces the number of
feature banks.

## 4. Stages

| ID | Work | Acceptance criteria | Status |
| --- | --- | --- | --- |
| S1 | Analytical model with one set of energy rules and a WS line buffer | Each correction is tested against a hand-calculated case | done |
| S2 | Screen and shortlist | Removals are counted by rule; every dataflow gets four places, including its fastest design within the targets | done |
| S3 | Runner with input and model hashes, resume, timeouts and logs | Tests cover resume, changed inputs, a changed model version, timeout, failure and empty search | done |
| S4 | Run E1-E3 | All runs complete or have a recorded failure; MAC counts match the padded shapes | done |
| S5 | Analysis and finalists | Tables regenerate from retained results; finalists follow section 6; `timeloop/README.md` updated | done |

**Evidence for S1-S3.** 17,488,576 configurations were screened (OS 10.9 M, WS 2.3 M, IS 2.3 M, RS 2.0 M; OS also varies
psum slots). 6,631,122 exceed the device and 9,109,915 more miss a design target.

**Evidence for S4-S5.** All 133 runs finished without failures, and MAC counts match the layer shapes. Network cycles of
the 18 E1 designs are within 0.1% of the model. The largest layer difference is 7%, for one E2 layer whose channels do
not divide the rows (`rs24x8l12crs_as_ws`, Conv2). Layer energy is 7% below to 13% above the model, mainly because Timeloop
also counts the operand registers.

**Weight-port limit.** Most shortlisted designs use the widest port, 2,048 bits (29 block RAMs, 3% of the device). The
screen therefore also evaluated 4,096 bits. At the 35% LUT target it cuts the fastest OS design from 1,655 to 1,640
cycles (0.9%) and the fastest IS design by 2.3%; WS and RS get slower because the wider port uses LUTs that the array
needs. The limit does not hide a better design and stays at 2,048 bits.

**Larger designs.** Among screened Pareto points, allowing 50% of every resource gives 1,015 cycles, and 70% gives 793.
The 35% and 25% targets, not the workload, set the speed of the shortlist.

## 5. Experiment matrix

**Shortlist rule (S2).** The first place of each dataflow goes to its fastest design within the targets. The other three
go to array shapes that stay within 5% of that dataflow's best in the most scenarios. A scenario is one objective
(cycles, or energy x cycles), LUT budget (12, 20, 25, 30, 35%), cost case (nominal, PE LUTs x0.7 or x1.5, other LUTs x2)
and multiplier family (LUT only, or any): 80 in total. The Milestone 1 `ref8x8` and the conventional `sq16x16` are added.

| ID | Question | Configurations | Runs |
| --- | --- | --- | ---: |
| E1 | Which complete designs are Pareto-optimal on the whole network? | 16 candidates and 2 references, 5 layers | 90 |
| E2 | With the same array, multipliers, port and drain, what does the dataflow change? | 3 arrays x 3 other dataflows x Conv1-3 | 27 |
| E3 | Can the RTL use half the weight port, feature bandwidth or psum slots? | `os32x8l9crs` x 3, `rs12x8l16crs` x 1; Conv1-3 and FC1 | 16 |

- **E2** uses the fastest array of each dataflow; WS and IS share one (32 x 4 x 12). All four dataflows use LUT
  multipliers there because DSP packing depends on the dataflow. FC layers are omitted because WS, IS and RS map them
  identically. Resources still differ, so they are reported beside the cycles.
- **E3** covers the performance finalist and the challenger expected before the sweep. Feature bandwidth is varied for OS only: for a pinned mapping
  the slowdown is a formula.
- **Removed from version 1:** the 8x larger search (E4) and mapping replay (E5). WS, IS and RS mappings are pinned, the
  replays were exact, and OS searches already reach the modelled cycle count. The `vs model` column exposes any search
  that does not.

### Architectures in E1

All use overlapped drain, weights in block RAM (358,592 bits) and two feature pages (6 KB). Conv1 runs as two 4-bit passes
except on `sq16x16`, which has 8-bit lanes. `crs` lanes reduce channels and kernel positions. DSP x4 and x2 are products per
DSP slice.

| Configuration | PEs | Lanes per PE | MACs per cycle | Multiplier | 18-bit psum storage | Weight port (b) | Feature banks x bits | Outputs drained per cycle |
| --- | --- | ---: | ---: | --- | --- | ---: | --- | ---: |
| `os32x8l9crs` | 32 x 8 | 9 | 2,304 | DSP x4 | 4 per PE | 2,048 | 40 x 36 | 64 |
| `os32x4l9crs` | 32 x 4 | 9 | 1,152 | LUT | 4 per PE | 2,048 | 32 x 36 | 32 |
| `os32x6l9crs` | 32 x 6 | 9 | 1,728 | DSP x4 | 4 per PE | 1,024 | 32 x 36 | 32 |
| `os16x8l9crs` | 16 x 8 | 9 | 1,152 | LUT | 1 per PE | 1,024 | 30 x 36 | 16 |
| `ws32x4l12crs` | 32 x 4 | 12 | 1,536 | LUT | 32 banks x 1,024 | 2,048 | 2 x 192 | 128 |
| `ws32x4l9crs` | 32 x 4 | 9 | 1,152 | LUT | 32 banks x 1,024 | 2,048 | 2 x 144 | 64 |
| `ws16x4l12crs` | 16 x 4 | 12 | 768 | LUT | 16 banks x 1,024 | 2,048 | 1 x 192 | 32 |
| `ws16x6l12crs` | 16 x 6 | 12 | 1,152 | LUT | 16 banks x 1,024 | 2,048 | 1 x 288 | 32 |
| `is32x4l12crs` | 32 x 4 | 12 | 1,536 | LUT | 32 banks x 64 | 2,048 | 8 x 192 | 32 |
| `is32x4l9crs` | 32 x 4 | 9 | 1,152 | DSP x2 | 32 banks x 64 | 2,048 | 8 x 144 | 32 |
| `is16x6l12crs` | 16 x 6 | 12 | 1,152 | LUT | 16 banks x 64 | 2,048 | 4 x 288 | 16 |
| `is16x4l12crs` | 16 x 4 | 12 | 768 | LUT | 16 banks x 64 | 2,048 | 4 x 192 | 16 |
| `rs24x8l12crs` | 24 x 8 | 12 | 2,304 | DSP x4 | 64 banks x 32 | 1,024 | 10 x 192 | 24 |
| `rs12x8l16crs` | 12 x 8 | 16 | 1,536 | DSP x4 | 32 banks x 32 | 2,048 | 10 x 256 | 12 |
| `rs12x4l16crs` | 12 x 4 | 16 | 768 | LUT | 16 banks x 32 | 2,048 | 8 x 256 | 12 |
| `rs12x8l9crs` | 12 x 8 | 9 | 864 | LUT | 32 banks x 32 | 2,048 | 10 x 288 | 12 |
| `ref8x8` | 8 x 8 | 1 | 64 | LUT | 8 per PE | 64 | 8 x 4 | 8 |
| `sq16x16` | 16 x 16 | 1 | 256 | LUT | 4 per PE | 256 | 16 x 8 | 64 |

**Command** (from the repository root; rerun it to resume):

```bash
uv run --locked --extra cpu python timeloop/scripts/run_m2.py
```

**Runtime.** About 15 s per run with two in parallel; allow 15-30 minutes on a 4-core host.

**Expansion rule.** Add an experiment only if a finalist changes after E1, or if a finalist lies on the edge of a parameter
range and extending it changes cycles by more than 5%.

## 6. Evaluation and selection

1. **Gate.** Remove designs above a device capacity, without a conflict-free banking scheme, or outside a design target.
2. **Pareto.** Keep non-dominated designs in (cycles, footprint, relative energy). Footprint is the largest percentage of
   LUTs, FFs, BRAM or DSPs, so LUT- and DSP-based designs share one area scale.
3. **Finalists for synthesis**, up to three:
   - *performance*: fewest cycles;
   - *balanced*: lowest cycles x footprint among the rest, the fallback if the first misses timing;
   - *challenger*: the same measure among dataflows not chosen yet, because the resource error may differ by dataflow.
4. **Risks reported, not gated:** LUTs with PEs x1.5, cycles with 10 instead of 2 overhead cycles per tile, fan-out, bank
   count, drain multiplexers, and the lowest-energy design when one energy class is wrong by 4x.
5. **Final choice after synthesis**, using measured LUT, FF, BRAM, DSP and WNS. No design is called feasible at 100 MHz
   before then.

### Results

Cycles and energy from Timeloop; resources are estimates. Full tables: [summary](../results/timeloop/m2/summary.md).

| Configuration | Cycles | Utilization | Relative energy | LUT % | FF % | BRAM % | DSP % | Cycles x footprint (k) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `os32x8l9crs` | 1,655 | 75% | 1.37 M | 29.9 | 12.7 | 5.4 | 22.9 | 49 |
| `rs24x8l12crs` | 2,221 | 56% | 1.52 M | 34.9 | 18.1 | 4.9 | 22.9 | 77 |
| `os32x6l9crs` | 2,534 | 65% | 1.40 M | 19.8 | 9.4 | 3.4 | 17.1 | 50 |
| `is32x4l12crs` | 2,898 | 64% | 1.69 M | 33.1 | 5.5 | 5.8 | 0.0 | 96 |
| `ws32x4l12crs` | 2,986 | 63% | 1.42 M | 34.5 | 6.4 | 7.3 | 0.0 | 103 |
| `os32x4l9crs` | 3,120 | 80% | 1.37 M | 22.3 | 6.8 | 4.9 | 0.0 | 70 |
| `rs12x8l16crs` | 3,321 | 56% | 1.38 M | 23.5 | 12.3 | 7.6 | 15.2 | 78 |
| `is32x4l9crs` | 3,413 | 73% | 1.71 M | 21.6 | 4.6 | 4.9 | 22.9 | 78 |
| `ws32x4l9crs` | 3,705 | 67% | 1.45 M | 22.7 | 4.8 | 7.1 | 0.0 | 84 |
| `os16x8l9crs` | 3,818 | 65% | 1.58 M | 19.2 | 3.8 | 3.3 | 0.0 | 73 |
| `is16x6l12crs` | 4,525 | 55% | 1.62 M | 21.6 | 4.2 | 4.9 | 0.0 | 98 |
| `rs12x8l9crs` | 4,737 | 70% | 1.57 M | 23.0 | 7.9 | 7.6 | 0.0 | 109 |
| `ws16x6l12crs` | 5,034 | 49% | 1.35 M | 18.9 | 4.2 | 5.4 | 0.0 | 95 |
| `is16x4l12crs` | 5,546 | 67% | 1.66 M | 16.9 | 3.1 | 4.5 | 0.0 | 94 |
| `rs12x4l16crs` | 5,550 | 67% | 1.39 M | 19.1 | 6.7 | 6.7 | 0.0 | 106 |
| `ws16x4l12crs` | 6,055 | 62% | 1.42 M | 14.3 | 3.2 | 5.3 | 0.0 | 87 |
| `sq16x16` | 12,142 | 92% | 2.76 M | 17.5 | 8.5 | 2.2 | 0.0 | 212 |
| `ref8x8` | 55,166 | 81% | 3.22 M | 4.5 | 3.9 | 1.6 | 0.0 | 250 |

**Finalists by the rule:** `os32x8l9crs` (performance), `os32x6l9crs` (balanced) and `ws16x4l12crs` (challenger).

**The challenger is weak.** Before the sweep it was `rs12x8l16crs`, which is now dominated by `os32x4l9crs` because of a 1.2%
energy difference, less than the energy proxy can resolve. `ws16x4l12crs` stays Pareto-optimal only because the shortlist
has no OS design that small. In the screen, OS needs 3,420 cycles at a 13.9% footprint against 6,055 at 14.3%. Over the
whole screened front, OS holds 76 of the 77 designs that are non-dominated in cycles and footprint.

**Provisional: output stationary, with `os32x8l9crs` as the reference design.** The [audit](MILESTONE_2_AUDIT.md) keeps the dataflow but
reopens the array shape, DSP limit and PE structure. The best WS, IS and RS designs have 1.6-1.7x the cycles x
footprint of `os32x8l9crs`, so the ranking changes only if the resource estimates are wrong by about that factor
between dataflows. Synthesise the OS blocks first; synthesise a challenger PE only if they cost much more than estimated.

**E2: the best dataflow depends on the array.** On Conv1-3 with equal arrays, OS is fastest on 32 x 8 x 9 lanes (1,512 cycles),
RS on 24 x 8 x 12 (1,911, against 2,070 for OS) and IS on 32 x 4 x 12 (2,672, against 2,755). OS leads overall because the
array shape that suits it is also the best one within the targets, not because it wins on every array.

**E3: buffers and ports of `os32x8l9crs`** (Conv1-3 and FC1):

| Halved | Cycles | Saving | Choice |
| --- | ---: | --- | --- |
| Partial-sum slots, 4 to 2 | +1.9% | FF -26%, LUT -3.8% | Good simplification if registers or timing are tight |
| Weight port, 2,048 to 1,024 b | +7.8% | BRAM -29% | Keep 2,048 b unless routing is difficult: block RAM is at 5% |
| Feature bandwidth | +23.4% | BRAM -20%, LUT -4.9% | Keep full bandwidth |

**Risks.** With PE LUTs x1.5, `os32x8l9crs` needs 38.0% of the LUTs, above the 35% target but within the device. Ten overhead cycles
per tile raise it to 1,895 cycles. The lowest-energy design changes when a coefficient is wrong by 4x, so **energy does
not decide the dataflow**.

The expansion rule allows more runs because a finalist changed. None were added: the change comes from an energy margin
that more Timeloop runs cannot resolve, and the challenger is not proposed for implementation.

## 7. Deliverables and next steps

- Inputs in `timeloop/{arch,constraints,prob}/m2/`; screening, statistics, mappings, logs, tables and plots in
  `results/timeloop/m2/`.
- Next: synthesise for the two OS finalists one PE (with its DSP packing), the feature banks and rotation, the weight port,
  and the drain path. Apply the gate again with measured costs before writing the parameterized RTL.

## 8. Limits of the evidence

- LUT, FF, BRAM and DSP figures are analytical estimates until synthesis. DSP packing is exact in arithmetic
  (`dsp_pack4`), but its LUT and timing cost is not verified.
- Latency assumes 100 MHz. Wide broadcasts and multiplexers may need more pipeline stages, which adds cycles per tile.
- Energy is a relative, dynamic, ASIC-derived proxy. It excludes static power, and LUT and DSP multipliers cost the same.
- WS, IS and RS results evaluate one mapping each; they are not proof of the best mapping for that dataflow.
- The model supplies spatial mappings, pinned loops and energy coefficients to Timeloop. Agreement checks the arithmetic,
  not the hardware.
- Writing pooled results into the feature banks, sharing the weight layout between convolution and FC layers, and image
  loading are not modelled.
