# Architecture exploration

One configuration file and one command take the XCZU9EG, the TinyCNV W4A4 workload and the project's objectives to a ranked shortlist, a Pareto front and
the list of Vivado runs that decides between the finalists.

## Run

```bash
uv run --locked --extra cpu python timeloop/scripts/explore.py          # everything; interrupt with Ctrl+C and repeat to resume
uv run --locked --extra cpu python timeloop/scripts/explore.py screen   # analytical part only, under four minutes, then cached
uv run --locked --extra cpu python timeloop/scripts/explore.py report   # rebuild the report
```

Inputs: [`timeloop/explore.toml`](../timeloop/explore.toml). Results: [`report.md`](../results/timeloop/explore/report.md), `pareto.csv`, `layers.csv`, `shortlist.json`
and `searches/` in `results/timeloop/explore/`. Then, on the machine with Vivado, `python3 experiments/synthesis/run.py synth` implements the shortlist
([details](../experiments/synthesis/README.md)).

## Method

| Step | What happens |
| --- | --- |
| 1. Screen | 3.2 million combinations of dataflow, array, multipliers per PE, multiplier type, partial sums, weight port, drain and banking. The [model](../timeloop/scripts/fpga_model.py) gives each layer its best unrolling and tiling. Designs above a device capacity are rejected |
| 2. Rank | Score = time x energy^0.25 x area^0.5. Area is the use of the scarcest resource |
| 3. Shortlist | LUT costs, pipeline latency and clock losses are drawn at random from stated ranges. The design with the lowest expected loss comes first; others are added only if they lower the expected loss of the set. A dataflow without a place adds its strongest design as a challenger |
| 4. Timeloop | Checks every layer of the shortlist, and searches Conv1-3 of the first two designs and of the first of every dataflow without a fixed dataflow. Finished runs with identical inputs are reused |
| 5. Synthesis | 14 Vivado runs measure LUTs, clock and DSP inference. Put the measured values into `[assumptions]` and run `screen` again |

Three kinds of numbers are kept apart in `explore.toml`:

- **Hard limits:** device capacities (DS891). No design may exceed them.
- **Assumptions:** AMD's utilization guideline ([70% LUT, 50% FF, 80% BRAM and DSP](https://docs.amd.com/r/2022.2-English/ug1393-vitis-application-acceleration/Timing-Closure-Considerations)),
  and the ranges for LUT cost, latency and clock. Synthesis replaces the ranges.
- **Preferences:** the exponents of the score. The former 25% DSP and 35% LUT budgets are gone.

## Result

**Output stationary (OS) with DSP-cascade multipliers.** `rtl_v2/` implements the first candidate, 16x8x36. Whether 32x8x27 is better is open.

### After implementation

[calibration.md](../results/timeloop/explore/calibration.md) ranks all designs again with the measured size and latency of 16x8x36:

- **Estimates were conservative:** the design uses 0.46x the estimated LUTs, 0.32x the FFs and 0.62x the block RAM. The DSP count was exact.
- **Latency is fixed, not per tile.** The array overlaps tiles and loses 187 cycles per image on 16x8x36 and on 32x8x27. The screen charges six cycles per
  tile, which favours large arrays: it gives 32x8x27 710 cycles, but its array alone needs 772 in simulation and the complete design about 810.
- **Dataflow holds.** With 5% clock loss per doubling, the best row-, weight- and input-stationary designs score 15%, 19% and 31% worse. They have not been implemented.
- **Array size is a near tie.** 32x8x27 scores 4% better at 5% clock loss and worse at 12%. With at most 1,152 DSPs, 16x8x36 is the best array and
  the implemented variant is within 3%.
- **What decides:** the clock of `S_32x8x27_fixed` against `S_16x8x36_fixed` in [experiments/synthesis](../experiments/synthesis/README.md). The larger array wins the score
  if it keeps about 93% of the clock.

The tables below are the estimates from before the implementation. `explore.toml` keeps its ranges so that they can be reproduced.

### Before implementation

| Design (rows x columns x multipliers per PE) | Cycles | LUT / DSP | Expected loss | Role |
| --- | ---: | --- | ---: | --- |
| OS 16x8x36 | 1,066 | 26% / 46% | 14% | Candidate: lowest expected loss, still fits if LUTs are badly underestimated |
| OS 32x8x27 | 710 | 40% / 69% | 14% | Candidate: best with nominal costs |
| WS 128x1x48 | 910 | 40% / 61% | 27% | Candidate: covers draws in which OS costs more than modelled |
| IS 64x1x72 | 1,419 | 35% / 46% | 82% | Challenger: strongest input-stationary design |
| RS 24x8x24 | 1,346 | 31% / 46% | 42% | Challenger: strongest row-stationary design |

- **Dataflow:** with nominal costs the best WS, RS and IS designs score 19%, 30% and 56% worse than the best OS design. OS wins 88% of the random
  draws and WS 12%. At equal use of the scarcest resource, WS needs 6-13% more cycles than OS.
- **DSP cascade:** without it the best design is 17% worse and sits at the LUT guideline (69%). With LUT multipliers it is 71% worse.
- **Preferences:** 32x8x27 or 64x4x27 wins for area exponents up to 0.75. At 1.0 the choice jumps to a design of 288 multipliers and 14,126 cycles, so the
  exchange rate between area and time is a project decision.

**What decides:** V1 (does Vivado build the cascade, at which LUT cost?) and V4 (clock of each OS array). If the cascade fails, remove `"cascade"` and
`"cascade2"` from `multiplier` and screen again. The synthesis modules cover the OS arrays and 48x8x12 with banked sums, not the WS candidate, so its LUTs and clock stay
unmeasured until such a module exists.

### Equal treatment of the dataflows

An earlier screen gave OS options that the others lacked and reported them as 75-116% worse. Corrected:

| Aspect | Before | Now |
| --- | --- | --- |
| Sums in the DSP cascade | OS only | All |
| Four products per DSP | OS and RS | All |
| Rows shared by channels and pixels | Optimized for OS; fixed rule for WS and IS | Optimized for all |
| Grid | 64 rows, where the best WS and IS designs sat | 256 rows; the best designs lie inside |
| RS processing element | Always charged for selecting and storing kernel taps | Only if the lanes do not cover a kernel row |
| Free Timeloop search | First two designs, both OS | Also the first design of every dataflow |

## Timeloop runs

**43 of 64 are finished.** The other 21 belong to the three `extra` designs, which do not take part in the selection; they are optional.

64 runs: 40 pinned (five layers of eight designs) and 24 free (Conv1-3 of eight designs). A run is repeated only when its inputs change.

- Five designs come from the shortlist. `extra` in `explore.toml` adds RS 48x8x12, WS 128x1x36 and IS 128x1x48, the best design of each other dataflow with
  nominal costs. To test another array, add it there as `"rs 24x8x12"`; it does not affect the selection.
- The first sweep's 133 runs and all runs finished for the two OS designs stay valid: the corrections changed the model of the other dataflows, not these inputs.
- Free Conv1 searches use one thread (`mapper_free_conv1.yaml`). With two, one thread gets a part of the mapspace with almost no valid mapping and never ends.
- For one-column arrays the free constraints name the only legal axis; this removes invalid mappings only.
- Timeloop does not see the overhead per tile and may choose smaller tiles. On Conv1 of OS 32x8x27 it uses four of eight partial sums: 232 cycles instead of
  192, which is also what the model gives for four.

## Open-dataflow search

[`open_search.py`](../timeloop/scripts/open_search.py) with [`open.toml`](../timeloop/open.toml) fixes only the array and lets Timeloop choose unrolling, loop order, tiling and the
place of the partial sums. It logs every sampled mapping, drops those that hardware cannot build, and ranks the rest by the objective above. Report:
`results/timeloop/open/report.md`.

```bash
uv run --locked --extra cpu python timeloop/scripts/open_search.py          # interrupt and repeat at will
uv run --locked --extra cpu python timeloop/scripts/open_search.py report   # rank again without searching
```

- **Dropped:** unfinished 18-bit sums outside a PE or bank. The free searches of `explore.py` allow this (all 15 finished ones skip the banks), so they bound
  cycles but do not show which dataflow is best.
- **FPGA terms:** weight port, four products per DSP only with paired channels and pixels, feature banks or line buffer, accumulator banks, drain, clock loss.
- **Check:** on the fixed mappings of all four dataflows the scorer reproduces the verified cycles exactly.
- **Limits:** random sampling, so a longer search can still improve a result. The adders inside a PE only sum over C, R and S. FC layers use the fixed mapping.
  Operand routing between the layer mappings is not charged, and Conv1 of 48x8x12 counts as whole-row streaming although its sampled loop order restarts every eight columns.

### Can one design run the selected mappings?

Yes, for all three arrays. [`plans.py`](../experiments/synthesis/shared/plans.py) turns the five layer schedules into the tables of one parameterized array, and RTL simulation
of the full-size arrays matches every golden sum. [Schedules, latency, utilization, energy proxy and resources](../results/timeloop/open/shared_design.md):

| Design | Cycles (simulated) | LUT / DSP (estimate) | Distinct input operands | Condition |
| --- | ---: | --- | ---: | --- |
| 32x8x27 open | 787 | 30% / 69% | 3,456 | None |
| 32x8x27 fixed OS | 772 | 28% / 69% | 432 | |
| 48x8x12 open | 1,050 | 23% / 46% | 2,304 | Loop order of Conv1 and Conv3 changed; Conv1 loads the weights cluster by cluster |
| 16x8x36 open | 1,037 | 17% / 46% | 1,152 | None |
| 16x8x36 fixed OS | 1,032 | 16% / 46% | 288 | |

- **Open mappings do not pay off.** On both output-stationary arrays the fixed mapping is slightly faster and needs 5-10% fewer LUTs, because every layer uses the same operand pattern.
  The open mappings only save input banks (24 against 40, 18 against 30).
- **48x8x12 loses to 16x8x36 fixed** with the same 1,152 DSPs: 2% more cycles, 14% more energy proxy and about 46% more LUTs. Its adder tree and banks cost more than local sums.
- **Partial sums:** the loop change shrinks the 48x8x12 banks from 128 to 16 sums, so LUTRAM replaces the block RAM that the search charged.
- **Weights:** repeating weights in the memory word replaces weight multiplexers within the 4,096-bit port. Only the FC layers of 48x8x12 need a 2:1 selection.
- **Input memory:** with one linear layout per layer, 16 to 40 banks serve every window without conflict. The write load of pooled results fits, but has no margin in Conv1
  of both open output-stationary designs.
- **Control:** one six-level loop nest with tables serves every design, so flexible mappings add tables, not state machines.
- **Decision left to synthesis:** 32x8x27 fixed and 16x8x36 fixed score within 3%, far inside the uncertainty of LUTs and clock.

## Defence

| Question | Answer |
| --- | --- |
| Why trust the formulas? | Timeloop reproduced the network cycles of 18 complete designs of all four dataflows within 0.1%. Their mappings were pinned, so this checks counting, not optimality |
| Are the mappings optimal? | The report gives a lower bound for any static mapping and compares free Timeloop searches with ours |
| Are resources measured? | No. That is why the shortlist is chosen under random cost errors and decided by synthesis |
| Is the energy real? | No. It is a relative proxy with a low weight |
| Why these ranges of parameters? | They extend past the device in every direction; the best designs lie inside |

Not covered: starting a layer before the previous one has drained (at most 17% of the cycles), DSPs at twice the logic clock, and implementations of other dataflows.
Zero skipping, Winograd and one engine per layer were only [estimated](MILESTONE_2_AUDIT.md#7-alternatives-not-explored).

Do not claim measured resources, clock or power for designs other than 16x8x36, or "optimal" without "under this model".

## Background

- [MILESTONE_2_PLAN.md](MILESTONE_2_PLAN.md): derivation of the model and the first sweep (133 runs), now the evidence for the model.
- [MILESTONE_2_AUDIT.md](MILESTONE_2_AUDIT.md): the review that led to this workflow.
