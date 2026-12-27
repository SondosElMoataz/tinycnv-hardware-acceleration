# Synthesis experiments

Sixteen out-of-context Vivado runs that replace the exploration's assumptions on LUTs, DSP use and clock. They do not touch the accelerator in `rtl/`.

| Run | Question |
| --- | --- |
| **S (5)** | What does one array that runs all five layers cost, by block, and which clock does it reach? 32x8x27, 48x8x12 and 16x8x36 with the mappings of the [open search](../../results/timeloop/open/shared_design.md), and the two output-stationary arrays with their fixed mappings as reference |
| **P (2)** | What does DSP packing save, against one DSP per product? |
| V1 (3) | Does the DSP cascade save the LUTs that the model expects, against LUT multipliers and products unpacked one by one? |
| V2 (2) | Does that hold for the 27 and 36 multipliers per PE of the shortlist? |
| V3 (2) | What do the banked feature windows of the shortlisted designs cost? |
| V4 (2) | Which clock does each full array reach, and with how many LUTs? |

**Status:** the packing ablation (P) is finished. The other runs have no retained result; the array size was settled by implementing the complete accelerator.

## DSP packing ablation

RTL V2 packs four W4A4 products into each DSP48E2 (Track C of the specification). The two runs implement the same block with packing on and off: one `pe_group` with
the parameters of RTL V2, that is four PEs with 36 multipliers each, cascades of nine and 16 partial-sum slots. `pe_group_unpacked.sv` uses one DSP per product and keeps the ports, operand skew,
register stages, cascade length, adder trees, accumulators and latency.

| Post-route, 4 ns, out of context | `P_packing_on` | `P_packing_off` |
| --- | ---: | ---: |
| Multipliers | 144 | 144 |
| DSP48E2 (in a cascade) | 36 (32) | 144 (128) |
| Products per DSP | 4 | 1 |
| LUT, whole slice | 824 | 768 |
| LUT, PEs only | 392 | 320 |
| FF | 1,423 | 1,439 |
| WNS / WHS (ns) | +1.106 / +0.039 | +1.341 / +0.047 |
| Latency (cycles) | 17 | 17 |
| Dynamic power (W) | 0.083 | 0.173 |
| of which DSPs (W) | 0.024 | 0.110 |
| Nets with recorded activity | 100% | 100% |

Packing needs a quarter of the DSPs for 72 more LUTs in the PEs, which separate the four fields at the end of each cascade, and 0.235 ns of slack. Both versions return every sum of the random,
worst-case and Conv2 vectors, and both routed netlists return the Conv2 sums. Power uses the activity of all 256 positions of Conv2 for two output channels of the trained network. The routed DSPs have the same
register settings (`AREG`, `BREG`, `MREG`, `PREG`); only the packed ones use the pre-adder.

Scope: this measures the block, not an accelerator. Its power, energy and slack must not be scaled to a complete design, where memories, routing and fan-out dominate. Only the DSP count carries over directly:
RTL V2 has 4,608 multipliers, and one DSP for each would exceed the 2,520 of the chip.

The layer pipeline of experiment 12 (on `main`) instantiates the same `pe_group` with the same lanes and cascades in Conv3, with four slots instead of 16, so the block-level result applies to it too. Its other layers use no DSPs.

| Path | Content |
| --- | --- |
| `rtl/pe_group.sv` | Four PEs with 9-36 multipliers each: LUT multipliers, packed DSPs unpacked per product, or a DSP cascade |
| `rtl/pe_group_unpacked.sv` | The DSP cascade with one DSP per product, for the packing ablation |
| `rtl/array_slice.sv` | Rows x columns of PEs with broadcast, chain skew and drain |
| `rtl/feature_window.sv` | Banked feature memory returning any window per cycle |
| `shared/plans.py` | Layer schedules of the S runs; generates tables, operand routing, memory contents and expected sums |
| `shared/rtl/`, `shared/tb/` | Shared array: loop control, banked input memory, weight memory, cells, partial sums, result select |
| `vectors.py`, `tb/` | Stimulus and self-checking testbenches |
| `tcl/`, `run.py` | Vivado flow, run list, resume and result tables |

## Run

On the development machine, `python3 experiments/synthesis/run.py package` writes `dist/synthesis.tar.gz` and its checksum. The archive is self-contained: the Vivado machine
needs Python 3.11 or later, Vivado 2026.2 and an XCZU9EG licence.

```bash
sha256sum -c synthesis.tar.gz.sha256 && tar -xzf synthesis.tar.gz && cd synthesis
source <Vivado 2026.2>/settings64.sh
python3 experiments/synthesis/run.py list
python3 experiments/synthesis/run.py synth --only '^P_' && python3 experiments/synthesis/run.py power --only '^P_'  # packing ablation
python3 experiments/synthesis/run.py synth --only 'V1_chain|V2'   # small: is the DSP cascade inferred?
python3 experiments/synthesis/run.py synth --only '^S_16x8x36'    # flexible against fixed mappings on the smallest array
python3 experiments/synthesis/run.py synth --only '^S_'           # the other three shared arrays
python3 experiments/synthesis/run.py synth                        # optional: remaining V runs
```

Finished runs are skipped, so any command can be interrupted and repeated. Another Vivado version is refused unless `--any-version` is given. Return `results/synthesis/`:
`summary.md`, `results.csv` and one report folder per run.

`run.py simulate` needs no Vivado: Icarus Verilog 12 for V and P runs (or `--simulator xsim`), Verilator 5 and a C++ compiler for S runs. `run.py power` covers V4 and P.

## What is checked

| Property | How |
| --- | --- |
| Shared arrays | Every partial sum of all five layers of the trained network on the full-size array, against the exported golden sums; cycles per layer in `simulation.csv` |
| Arithmetic | Every sum compared with integer references: random data, worst case, and Conv2 of the trained network, which also has to match its exported golden sums |
| Guard bits | Worst-case tiles drive each 11-bit field to +-945 with all sign and borrow combinations |
| Latency and initiation interval | Measured by the testbench; tiles follow each other without a gap |
| DSP inference | DSP, cascade, MREG and PREG counts read from the routed design and compared with the expected ones |
| LUT overhead | Total and PE-only LUTs per multiplier, next to the prediction; the difference is skew, broadcast and drain |
| Clock | Post-route slack at 4 ns; `fmax_mhz` is derived from it, `image_us` is modelled cycles / `fmax_mhz` |

## Feed the results back

1. `cascade_lut_factor` in `timeloop/explore.toml` = `pe_lut_per_multiplier` / `predicted_pe_lut_per_multiplier`; narrow its range around the measured value.
2. Set the two `clock_loss` ranges so that they reproduce the `fmax_mhz` ratios of V4.
3. Run `explore.py screen` again. If the first design changes, implement the new shortlist; otherwise the architecture is confirmed.

## Limits

- The S runs contain no thresholds, pooling, write-back or host I/O. `shared_design.md` estimates the threshold and pooling LUTs separately; they are the largest block.
- Layer-select registers get a four-cycle path, because `mode_i` must be stable for six cycles before `start_i`.
- Runs are out of context, so clocks are optimistic.
- Weight-stationary 128x1x48 has no module.
- V3 has one window shape and one map size; the S runs contain the complete input memory.
- The synthesis and power flows have run in Vivado 2026.2 for the P runs; V4 power has not run.
