# Synthesis experiments

Fourteen out-of-context Vivado runs that replace the exploration's assumptions on LUTs, DSP use and clock. They do not touch the accelerator in `rtl/`.

| Run | Question |
| --- | --- |
| **S (5)** | What does one array that runs all five layers cost, by block, and which clock does it reach? 32x8x27, 48x8x12 and 16x8x36 with the mappings of the [open search](../../results/timeloop/open/shared_design.md), and the two output-stationary arrays with their fixed mappings as reference |
| V1 (3) | Does the DSP cascade save the LUTs that the model expects, against LUT multipliers and products unpacked one by one? |
| V2 (2) | Does that hold for the 27 and 36 multipliers per PE of the shortlist? |
| V3 (2) | What do the banked feature windows of the shortlisted designs cost? |
| V4 (2) | Which clock does each full array reach, and with how many LUTs? |

**Status: no result is retained yet.** `V1_chain_9` was routed once with an earlier source, in which Vivado moved one partial-sum adder into a tenth DSP. The adder is now kept in
LUTs, and the complete accelerator has exactly the expected 1,152 DSPs. Next: `S_32x8x27_fixed` and `S_16x8x36_fixed`, which decide the array size, then V1 as the
DSP packing ablation. A clone runs the same commands as the package.

## DSP packing ablation: pending

RTL V2 packs four W4A4 products into each DSP48E2 (Track C of the specification). V1 implements the same four PEs with nine multipliers each in three ways:

| Run | Multipliers |
| --- | --- |
| `V1_lut_9` | LUTs only: the reference without DSPs |
| `V1_split_9` | Packed DSPs, every product unpacked |
| `V1_chain_9` | Packed DSPs, sums in the cascade: the version in RTL V2 |

It is done when all three are routed with this source and `results/synthesis/summary.md` gives their LUTs, DSPs and clock. Two limits: it compares a slice, not the complete accelerator, and no
run uses one DSP per product, so the factor of four per DSP follows from the DSP count and not from a comparison.

| Path | Content |
| --- | --- |
| `rtl/pe_group.sv` | Four PEs with 9-36 multipliers each: LUT multipliers, packed DSPs unpacked per product, or a DSP cascade |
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
python3 experiments/synthesis/run.py synth --only 'V1_chain|V2'   # small: is the DSP cascade inferred?
python3 experiments/synthesis/run.py synth --only '^S_16x8x36'    # flexible against fixed mappings on the smallest array
python3 experiments/synthesis/run.py synth --only '^S_'           # the other three shared arrays
python3 experiments/synthesis/run.py synth                        # optional: remaining V runs
```

Finished runs are skipped, so any command can be interrupted and repeated. Another Vivado version is refused unless `--any-version` is given. Return `results/synthesis/`:
`summary.md`, `results.csv` and one report folder per run.

`run.py simulate` needs no Vivado: Icarus Verilog 12 for V runs, Verilator 5 and a C++ compiler for S runs. `run.py power` covers V4 only.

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
- The synthesis flow has run in Vivado 2026.2 for V1_chain_9 only; the power flow was tested against stubs.
