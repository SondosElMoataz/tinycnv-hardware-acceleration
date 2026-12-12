# TinyCNV RTL

## 1. Package

[tinycnv_pkg.sv](tinycnv_pkg.sv) defines widths, signal types and layer names.

## 2. [MAC](common/mac.sv)

On each rising clock edge, an enabled MAC adds one unsigned activation times
one signed weight to the running sum. Starting from zero, inputs (5, −2) and
(3, 4) give −10, then 2. Disabling the MAC holds the sum. A low `rst_ni` or
high `clear_i` clears it on the next edge, even when enabled.

Set `ACT_WIDTH` to 8 for Conv1 and 4 for later layers. Keep `WEIGHT_WIDTH` at 4
and `ACC_WIDTH` at 32 for TinyCNV. A sum that exceeds the chosen width wraps.

## 3. [Register file](common/register_file.sv)

Stores `DEPTH` words of `DATA_WIDTH` bits each. When `write_enable_i` is high,
the rising clock edge writes one word. The read output follows `read_addr_i`
without waiting for a clock. Reading the address being written shows the new
value after the edge. Write each location before reading it and use addresses
from 0 through `DEPTH - 1`.

## 4. [Adder tree](common/adder_tree.sv)

Adds signed inputs in parallel pairs without a clock. For three inputs it
computes `(a + b) + (c + 0)`. The generate loops build the adders in hardware.
The output uses `DATA_WIDTH + $clog2(NUM_INPUTS)` bits so the full sum fits.

## 5. [Dual-port RAM](common/dual_port_ram.sv)

One port writes and one reads on the same rising edge. Unlike the register
file, the read output updates only on an enabled edge. Reading and writing
the same address returns the old word. Initialize locations before reading.

## 6. [MaxPool](common/maxpool.sv)

Compares unsigned values without a clock. Supply four activated pixels from
one channel's 2×2 window. The caller selects windows with stride 2.

## 7. [Activation](activation.sv)

For Conv1–3 and FC1, supply the current channel's 15 signed thresholds.
Set `negative_i` for a negative folded slope. The circuit counts thresholds
at or below the oriented sum (negated for negative slopes), producing 0–15.
Pool **after** activation for convolutions. FC2 uses the raw signed sum.

## 8. [Processing element](pe.sv)

Load signed weights into the local register file with `weight_write_i`.
Pulse `clear_i` for one edge, then present one activation and weight read
address per enabled edge. The MAC keeps its sum across pauses and weight
reloads. With the default 8-bit input, zero-extend 4-bit hidden activations.
Reset clears the sum and leaves stored weights unchanged.

## Verification

The [PE](tb/tb_pe.sv), [RAM](tb/tb_dual_port_ram.sv) and
[activation and pooling](tb/tb_postprocess.sv) benches use synthetic inputs.
To simulate one from the repository root, set `bench` to its module name.

```bash
bench=tb_pe
iverilog -g2012 -s "$bench" -o "/tmp/$bench" rtl/tinycnv_pkg.sv rtl/common/*.sv rtl/pe.sv rtl/activation.sv "rtl/tb/$bench.sv" &&
vvp "/tmp/$bench"
```

For checkpoint-based checks, see the [folding contract](../docs/requirements.md)
and [integer reference and export tasks](../docs/PLAN.md#model-to-hardware-handoff).

### Checkpoint-based activation simulation

[Generate vectors](tb/folded_vectors.py) and run the
[activation bench](tb/tb_folded_activation.sv) from the repository root.
Use the directory containing `cifar-10-batches-py` as the data root.
Omit `--data-root data` for threshold boundary cases only.

```bash
uv run --locked --extra cpu python -m rtl.tb.folded_vectors --data-root data
iverilog -g2012 -Wall -s tb_folded_activation -o build/folded.vvp \
    rtl/activation.sv rtl/tb/tb_folded_activation.sv && vvp build/folded.vvp
```

The generator checks the W4A4 checkpoint hash against the
[folding audit](../results/seed42-v1/bn-folding.json). It writes decimal
fixtures to `build/folded_activation.txt` in Conv1, Conv2, Conv3, FC1 order.
Each channel has a negative-slope flag, case count, 15 thresholds and pairs
of signed accumulator values and expected unsigned codes.

Icarus 12.0 matched all 8,432 boundary cases against the Python fold and
459,776 pre-pool codes against Brevitas on the audit's 16 validation images.
Python computes each stage's integer sums from Brevitas inputs. Only the
activation runs in RTL, so this check does not measure network accuracy.
