# Milestone 2 exploration audit

> Review of the first sweep, kept as evidence. Its open questions are now handled by the [unified exploration](SWEEP_GUIDE.md), which replaces the follow-up
> studies planned here and the project's own resource budgets. Where numbers differ, the exploration report is current: in particular, the comparisons between dataflows below predate the
> [corrections](SWEEP_GUIDE.md#equal-treatment-of-the-dataflows) that gave all dataflows the same options.

Question: does the exploration justify an architecture, or only rank the designs it happened to shortlist? Figures are model
estimates unless marked otherwise. Sources: [analysis](../results/timeloop/m2_audit/analysis.md),
[side checks](../results/timeloop/m2_audit/side_checks/) and the [first sweep](MILESTONE_2_PLAN.md).

## Verdict

- **Supported:** output stationary (OS) as the base dataflow, about 2,048 bits of weight port, and gating rather than skipping zeros.
- **Not supported yet:** `os32x8l9crs` as the best architecture. Its shape is one of several within 10%, and the project's own 25% DSP
  limit, fixed 100 MHz clock and one DSP PE structure decide its size.
- **Provisional:** larger arrays, but only with the DSP cascade. No design is selected before synthesis.
- **Largest gaps:** the DSP PE structure, the clock, the DSP limit, and wide PEs in few columns.

## Findings

### 1-2. Coverage and isolation

| Parameter | Explored? | Gap |
| --- | --- | --- |
| Array size and shape | 11 x 11 shapes | One and two columns were missing |
| Multipliers per PE | 1-16 | 18-144 were missing; 27 and 36 are competitive |
| Unrolling | One rule per dataflow | Hybrids, such as channels and pixels on one axis |
| Dataflow | OS, WS, IS, RS with fixed mappings | Mappings chosen by Timeloop |
| Weight port, slots, drain | Full factorial | None that matters |
| DSP use | 1, 2 or 4 products, unpacked one by one | Summing in the DSP cascade |
| Clock | Fixed at 100 MHz | The specification asks for the post-route clock |
| Execution | One layer at a time | Layer pipelining, checked below |

The screen was a full factorial, but it kept only winners, so no effect could be isolated from its output. E1 changes many parameters at
once and supports only "which of these is better". E2 (dataflow) and E3 (one buffer or port) isolate effects, on three arrays and two designs.
The audit recomputed the raw space. In OS designs of 256-4,608 multipliers, rows and columns explain 40% of the variation in cycles. For
multiplier efficiency, multipliers per PE (26%) and the weight port (13%) matter most. Pairwise interactions stay below 8% each.

### 3. Where the 49x over the 8 x 8 RTL comes from

80,910 modelled cycles (80,974 in RTL simulation) to 1,655. **Exact split: 36x more multipliers x 1.36x better utilization** (55% to 75%).

| Change applied alone to the 8 x 8 design | Cycles | Speedup |
| --- | ---: | ---: |
| 36x multipliers only (32 x 8 x 9) | 42,106 | 1.9x |
| Weight port, drain and overlap only | 45,081 | 1.8x |
| Both, with the slot and Conv1 changes | 1,655 | 48.9x |

- The effects multiply: each is almost worthless alone. Averaged over every order, compute contributes 5.7x, weight port, drain and overlap
  9.5x, and the slot and Conv1 changes 0.91x.
- **Dataflow contributes nothing to this speedup**: both designs are OS. Its value is counterfactual: on the 32 x 8 x 9 array, Conv1-3 take 1,512
  cycles with OS, 1,908 with RS, 2,188 with IS and 2,540 with WS.
- 8 x 8 loses 44% of its time to stalls, mostly to draining one output per cycle. A drain of one output per row and cycle, overlapped with compute,
  and a 64-bit weight port would already give 48,254 cycles (1.7x) with the same 64 multipliers.
- The 36x multipliers cost an estimated 6.8x the LUTs plus 576 DSPs.

### 4. Bottlenecks and arithmetic intensity of `os32x8l9crs`

| Layer | Cycles | MAC utilization | Issued-operation utilization | MACs per byte read | Limit |
| --- | ---: | ---: | ---: | ---: | --- |
| Conv1 | 432 | 44% | 89% | 30 | Two 4-bit passes per 8-bit pixel |
| Conv2 | 544 | 94% | 94% | 45 | Compute |
| Conv3 | 536 | 96% | 96% | 45 | Compute |
| FC1 | 132 | 22% | 22% | 2 | Weight port: each weight is used once |
| FC2 | 11 | 3% | 3% | 2 | Too small to matter |

Of all cycles, 75% do useful work, 12% are the second Conv1 pass, 6% idle multipliers (FC), 4% tile overhead and 4% stalls.

### 5. Independence of Timeloop

Timeloop mostly **confirmed** the model. Array factors were pinned in every run, and OS Conv2 had one spatial option and 45 tilings to
choose from. Matching cycles therefore check arithmetic, not optimality, and the check covered only designs that the model preferred.

Trial runs show that a free search is practical. On 32 x 8 x 9, Timeloop chose Conv3 with channels and columns on the rows (C8, Q4) and image
rows on the columns: none of the four families. It needs the same 512 cycles. Study groups A-C below test this systematically.

An independent bound limits what better mappings can bring. **No static mapping of any dataflow on 2,304 multipliers can finish in fewer than 1,537 cycles**
with a 2,048-bit port and 4-bit multipliers, before any overhead. `os32x8l9crs` needs 1,655, so at most 7% is left.

### 6. Mixed dataflows and configurable mappings

- Choosing the best of the four dataflows per layer, with free switching, gains 0.3% (median) and 5% (90th percentile) over the best single
  dataflow on the same array. It helps only arrays that fit badly.
- Hardware for two dataflows needs the larger of each resource. At 35% LUT (LUT multipliers) the best mixed design takes 2,876 cycles against 2,153 for
  pure OS. The bound above leaves too little to recover that cost.
- Layer-specific **unrolling** inside OS is already used (Conv2 and Conv3 on different P and Q, FC on neurons) and should be kept.

### 7. Alternatives not explored

| Alternative | Estimate | Judgement |
| --- | --- | --- |
| Sum nine packed products in the DSP cascade, unpack once | `os32x8l9crs` falls from 29.9% to 19.3% LUT. Nine is the exact limit: 9 x 105 = 945 < 1,024 (tested) | **Highest priority.** The best reason so far for 9, 27 or 36 multipliers per PE |
| Clock above 100 MHz | Latency falls in proportion | **High priority**; needs synthesis |
| Wide PEs, few columns (32 x 2 x 36, 16 x 4 x 36) | 10-11% more cycles than 32 x 8 x 9 with 16-18 feature banks instead of 40, 7-11% less energy proxy | **High priority** |
| More than 25% DSP | 927 cycles at 46% DSP with the cascade, against 1,627 at 23% | See [DSP budget](#10-dsp-budget) |
| One engine per layer (FINN style) | An image every 1,536 cycles with 2,304 multipliers, but up to four times the latency | Belongs to the FINN comparison |
| Zero skipping | 43-63% of hidden inputs are zero (16 test images), but all inputs of one step on 8 columns are zero only 6% (Conv2) or 1% (Conv3) of the time | Gate, do not skip. Separate queues per PE would remove the shared weight broadcast |
| Winograd 3 x 3 | 2.25x fewer products, each on wider operands that no longer pack four per DSP | Not promising at 4 bits |

### 8. Diminishing returns

- **Multipliers:** doubling gives 1.9x up to 2,304 and 1.8x to 4,608, then 1.5x to 9,216. The knee is near 4,600, twice the current size.
- **Weight port at 2,304 multipliers:** 1,024 bits costs 8% more cycles than 2,048; 4,096 saves 1%. At 4,608 multipliers: 14% and 2%.
- **Drain:** on 32 x 8 x 9, two outputs per row instead of one save 10% of the cycles; four save 1% more. **Slots:** more than two give under 2%.

### 9. Robustness

- OS is fastest at every uniform budget from 5% to 80%. The gap to the next dataflow is 1.5-1.9x, but only 1.1-1.4x with LUT multipliers: part of the
  advantage is that OS can pack four products per DSP.
- OS stays first until its LUTs are underestimated by about 1.75x relative to the others.
- With random cost errors and clock penalties, OS wins 94% of 300 draws, but the *shape* is open: 16 x 4 x 36 wins 32%, 32 x 2 x 36 22% and
  32 x 8 x 9 10%. The error ranges are assumptions.
- **Energy:** measured static power is 86% of the 8 x 8 total. If dynamic energy per image stayed at the measured 83 uJ, static energy would be only 11% at
  1,655 cycles. Data movement then decides efficiency, so its FPGA cost has to be measured, not taken from the proxy.

### 10. DSP budget

Fastest OS design within 35% LUT, 35% FF, 25% BRAM and a 2,048-bit port
([all tables](../results/timeloop/m2_audit/analysis.md#dsp-budget)):

| DSP budget | Cascade PE | Cycles | DSP / LUT used | MAC utilization | Cycles, pipeline exposed | Current PE, cycles |
| ---: | --- | ---: | --- | ---: | ---: | ---: |
| 12.5% | 32x4x9 | 3,039 | 11% / 23% | 82% | 3,429 | 3,039 |
| **25% (reference)** | 64x4x9 | 1,627 | 23% / 30% | 77% | 1,835 | 1,655 |
| 37.5% | 32x4x27 | 1,210 | 34% / 28% | 69% | 1,508 | 1,353 |
| **50%** | 64x8x9 | 927 | 46% / 34% | 67% | 1,191 | 1,353 |
| 62.5% | 32x4x48 | 858 | 61% / 34% | 54% | 1,110 | 1,353 |
| 75-100% | 64x4x27 | 714 | 69% / 35% | 58% | 1,094 | 1,353 |

`Exposed` charges a 15-cycle pipeline to every tile and picks its own fastest design.

- **From 23% to 46% DSP:** 1.76x fewer cycles for 2x the DSPs (1.54x if the pipeline is exposed).
- **From 46% to 69% DSP:** 1.30x for 1.5x the DSPs, and only 1.09x if the pipeline is exposed. This is where returns diminish: near 4,608 multipliers.
  It is not a sharp knee, and it moves up if tiles overlap in the pipeline and down if the larger array clocks slower.
- **The cascade is a precondition.** With products unpacked one by one, LUTs run out at 34% DSP. Allowing 50% LUT moves that limit to 46%.
- **Shape stays open.** At 46% DSP, 64x4x18 needs 987 cycles with 36 feature banks against 927 with 60 for 64x8x9.
- A 6% slower clock cancels that difference, and one of 30% cancels the step from 46% to 69%. Synthesis therefore decides.

## Consequences

- One [workflow](SWEEP_GUIDE.md) screens against device limits, ranks by stated objectives and shortlists under cost uncertainty.
- 21 Timeloop runs check the shortlist. Random designs, larger searches and separate runs per DSP budget were dropped: they would not change the choice.
- 11 Vivado runs of [standalone modules](../experiments/synthesis/README.md) decide between the finalists.

## Limits

The bound covers static mappings with 4-bit multipliers and no zero skipping. Cascade costs, clock behaviour and all resources are estimates. The LUT
and clock error ranges are assumptions. Sparsity was measured on 16 test images.
