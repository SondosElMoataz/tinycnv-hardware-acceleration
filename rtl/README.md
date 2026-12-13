# TinyCNV SystemVerilog accelerator

[tinycnv_top.sv](tinycnv_top.sv) runs Conv1, Conv2, Conv3, FC1 and FC2
sequentially on one output-stationary array. [files.f](files.f) gives the
synthesis source order. Run all commands from the repository root.

## Architecture

```text
  ┌────────────────────┐                     ┌─────────────────────┐
  │ W4 weights         │                     │ RGB8 / A4 features  │
  │ 11,254 × 32 bits   │                     │ 2 pages × 8 banks   │◄──┐
  └──────────┬─────────┘                     └──────────┬──────────┘   │
             │ eight weights                   eight inputs            │
             │                         A0    A1    …    A7             │
             │                          ↓     ↓         ↓              │
             │                       ┌─────────────────────┐           │
             ├────────────────── W0 ►│ PE    PE    …    PE │           │
             ├────────────────── W1 ►│ PE    PE    …    PE │           │
             │                       │  ⋮     ⋮          ⋮ │           │
             └────────────────── W7 ►│ PE    PE    …    PE │           │
                                     └──────────┬──────────┘           │
                                                ▼                      │
                     FC2 logits ◄────── signed 32-bit sum              │
                                                │ Conv1–3, FC1         │
                                     ┌──────────▼──────────┐           │
                15 thresholds ──────►│ Folded BN + ReLU    ├── FC1 ────┤
                direction bit ──────►│ unsigned A4 output  │           │
                                     └──────────┬──────────┘           │
                                                ▼                      │
                                         2 × 2 MaxPool ────────────────┘
```

### Inside one processing element

```text
  Row weight ────────┐      Column input
                     ▼           │
               ┌───────────┐     │
               │ Isolation │◄────┤ zero detection when enabled
               └─────┬─────┘     │
                     ▼           │
                    [×] ◄────────┘
                     │
                     ▼
               ┌──► [+]
               │     │
               │     ▼
               │  ┌──────────────────┐
    slot_i ──────►│ Partial-sum RF   │
               └──┤ 8 × signed 18 b  ├──► sign extension on drain
                  └──────────────────┘
```

The [MAC](common/mac.sv) updates one slot per enabled rising edge.
Synchronous active-low reset and clear zero every slot. The [PE](pe.sv)
defaults to one 32-bit slot and a local [weight RF](common/register_file.sv)
with asynchronous reads. The [array](pe_array.sv) selects eight slots,
18-bit sums and direct row weights. The shared RAM output holds each weight
word for eight convolution slots. The largest bias-free sum bound is
107,520, within the signed 18-bit range. Adding bias requires a new
[bound](../docs/requirements.md#batchnorm-folding-reference-h01).

With `ZERO_GATING=1`, a zero activation isolates the multiplier's weight
input and inhibits the accumulator write. The controller still issues the
same operations. The [adder tree](optimizations/adder_tree.sv) is available
for parallel products. The current array uses one MAC per PE.

### Scheduling and banking

The [controller](controller.sv) clears a tile, issues reads, waits one cycle
for the last synchronous RAM read, then drains one sum per cycle. Every
convolution tile covers eight channels and an 8 × 8 spatial region.
The [address generator](address_generator.sv) maps each column to a pixel.
The slot selects the remaining spatial coordinates within the tile.

| Layer | Positions per issue | Input bank modulo 8 | MACs per output | Tiles |
| --- | --- | --- | ---: | ---: |
| Conv1 | 1 × 8 | x | 27 | 32 |
| Conv2 | 2 × 4 | x + 4y | 144 | 16 |
| Conv3 | 4 × 2 | x + 2y | 288 | 8 |
| FC1 | Column 0 | feature index | 1,024 | 8 |
| FC2 | Column 0 | feature index | 64 | 2 |

The [global buffer](global_buffer.sv) uses eight synchronous
[RAMs](common/dual_port_ram.sv) of 1,024 bytes each. One 4 KiB page feeds
the current layer while the other receives outputs in the next layer's bank
order. The word address within a bank is the CHW index divided by eight.
Invalid convolution coordinates supply zero. Conv3 writes in linear CHW
order for FC1. FC2 masks six unused rows in its final group.

The spatial factors follow [Timeloop](../results/timeloop/summary.md).
The RTL uses separate weight and feature ports, byte-wide feature lanes,
and eight slots even on Conv3. It drains the PE slots directly, omitting
the modeled intermediate AccBuf. These changes affect storage, traffic
and cycles. The modeled energy ratios cannot predict FPGA power.

## Host interface

1. Assert `rst_ni=0` for at least one rising edge. Reset leaves RAM contents
   intact. Load all memories before the first inference.
2. With `busy_o=done_o=0`, assert `load_i` for each write. Addresses are
   word indices within the selected region. Data is sampled on rising edges.
3. Deassert `load_i` and pulse `start_i` for one idle edge. Capture each
   valid output without backpressure. After the one-cycle `done_o` pulse,
   reload the image for the next inference. Weights and thresholds persist.

| `kind_i` | Address range | `data_i` |
| --- | --- | --- |
| 0 | 0–3,071 | One unsigned RGB byte in bits 7:0, CHW order |
| 1 | 0–11,253 | Eight signed W4 codes, row 0 in bits 3:0 |
| 2 | 0–2,815 | Per channel, 15 signed 32-bit thresholds followed by a negative-slope flag in bit 0 |

Weight groups follow layer order, then output groups of eight, then C/R/S
or FC feature index. The final FC2 group is zero padded. Layer word offsets
are 0, 54, 630, 2,934 and 11,126. Thresholds follow Conv1–3 and FC1 channel order.

On `valid_o`, sample `layer_o` (0–4), `index_o` (unpooled CHW or neuron
index), `sum_o` and `code_o`. The [activation](activation.sv) counts
thresholds at or below the oriented sum. FC2 sets the code to zero and
returns the ten signed logits on `sum_o`. On `write_o`, `write_index_o`
and `write_code_o` identify the [pooled](common/maxpool.sv) value or FC1
code written to the next page. Drain order groups 2 × 2 windows, so use
indices rather than assuming raster order.

## Reproduce verification

Use the retained [W4A4 checkpoint](../artifacts/seed42-v1/w4a4/best.pt)
and CIFAR-10 under `data/cifar-10-batches-py`.

```bash
uv run --locked --extra cpu python -m rtl.tb.folded_vectors --data-root data
bash rtl/tb/run.sh
```

The [generator](tb/folded_vectors.py) checks the checkpoint digest and the
16 validation indices from the [folding audit](../results/seed42-v1/bn-folding.json).
It writes disposable simulation inputs to `build/rtl/` from the
[integer model](../model/integer_reference.py). `run.sh` also replays the
exported [golden vectors](../artifacts/seed42-v1/hw/README.md) for test images
0–15 with `+DIR=artifacts/seed42-v1/hw`. The [system bench](tb/tb_tinycnv_top.sv) loads
only the image, weights and thresholds into hardware. It checks every
intermediate sum, code, pooled output and logit by index, including missing
or repeated outputs. Only RAM collisions and exceptional activation cases
use constructed unit-test stimuli.

[Simulation results](../results/rtl/simulation.csv) cover both gating settings
with Verilator 5.020. Icarus 12.0 also checked the first baseline image and
the component benches. Each image took 80,974 busy cycles, excluding reset and
host transfers. These comprise 52,096 issue cycles, 28,746 drain cycles and
132 clear/flush cycles. Across 16 images, zero gating reduced enabled
accumulator writes from 45,885,440 to 24,874,320 (45.8%) with identical outputs.
These counts include padding. They do not establish power savings, full
test-set accuracy or timing closure. The exported test-set vectors also pass in both settings.

## Implementation and benchmark

The Custom RTL column of the comparison matrix combines bench cycle counts
with post-route Vivado reports for `xczu9eg-ffvb1156-2-e`. Vivado 2026.2
needs a licence covering this part (the free tiers do not); point
`XILINXD_LICENSE_FILE` at it. Run from the repository root, once per gating
setting `G` (0 or 1) at a 10 ns clock:

```bash
source <Vivado install>/settings64.sh

# 1. Cycles and issued MACs of bit-accurately verified images.
build/osG/Vtb_tinycnv_top +IMAGES=16 | tee build/rtl/sim_gatingG.log

# 2. Out-of-context implementation, timing and utilization reports.
vivado -mode batch -source rtl/vivado/implement.tcl -tclargs build/vivado/gatingG 10 G

# 3. Functional netlist of the routed design.
vivado -mode batch -source rtl/vivado/funcsim.tcl -tclargs build/vivado/gatingG

# 4. Simulate the netlist on a CIFAR-10 image and record SAIF. The bench
#    paths are relative to the repository root, hence the two links.
mkdir -p build/xsim_net && cd build/xsim_net && ln -sfn ../../rtl rtl && ln -sfn .. build
xvlog ../vivado/gatingG/funcsim.v $XILINX_VIVADO/data/verilog/src/glbl.v
xvlog -sv -d NETLIST rtl/tb/tb_tinycnv_top.sv
xelab tb_tinycnv_top glbl -L unisims_ver -L secureip -debug typical -s net_gatingG
SAIF=build/rtl/net_gatingG.saif xsim net_gatingG -testplusarg IMAGES=1 -tclbatch rtl/vivado/saif.tcl
cd ../..

# 5. Post-route power with that SAIF.
vivado -mode batch -source rtl/vivado/power.tcl \
    -tclargs build/vivado/gatingG build/rtl/net_gatingG.saif

# 6. Matrix metrics (refuses results with WNS < 0).
uv run --locked --extra cpu python -m rtl.benchmark \
    --sim-log build/rtl/sim_gatingG.log --vivado build/vivado/gatingG \
    --output results/rtl/gatingG
```

[`rtl.benchmark`](benchmark.py) reports latency as mean busy cycles × the
implemented clock period, throughput as 1000 / latency, energy as on-chip
power × latency and GOPS/W from twice the issued MACs. It also records the
WNS-based Fmax estimate, resource counts and the power-report confidence.

Power-estimate notes:

- Behavioral SAIF (`saif.tcl` on the RTL bench) matched only 2–3% of routed
  nets, leaving most activity vectorless. The routed funcsim netlist matches
  99% (confidence High). The `NETLIST` define drops the bench's internal
  activity counters, which do not exist in the netlist, and waits for the
  100 ns global set/reset of `glbl.v` before loading.
- Gate-level simulation takes about 13 minutes per image, so the SAIF covers
  one image. Its window includes weight, threshold and pixel loading.
- SAIF toggle rates are per simulated time; the bench clock is 10 ns, so
  implement at 10 ns.
- Vivado power is chip level, whereas GPU power is board level.

Results (Vivado 2026.2, 100 MHz) are in [results/rtl/gating0](../results/rtl/gating0)
and [results/rtl/gating1](../results/rtl/gating1), with the reports. Both
meet timing (WNS +0.850 / +0.766 ns) at 0.810 ms per image. Gating adds
2,386 LUTs and raises dynamic power from 0.102 to 0.115 W; total on-chip
power is 0.723 / 0.736 W. The routed netlists reproduce the integer outputs
of the simulated image.
