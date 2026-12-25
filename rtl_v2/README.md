# TinyCNV accelerator, 16x8x36

Runs Conv1-3, FC1 and FC2 from pixels to integer logits on one output-stationary array of 16 x 8 PEs with 36 W4A4 multipliers each. It
implements the `16x8x36_fixed` design of the [exploration](../results/timeloop/open/shared_design.md). [`rtl/`](../rtl/README.md) is the
8 x 8 baseline.

**Simulated: 1,070 cycles per image, 1,078 between images** (baseline: 80,974). Not implemented in Vivado yet; size, clock and power are open.

```text
pixels --> feature memory --> operand routing --> 32 cells --> 64 thresholds --> pooling --+--> logits (FC2)
             30 banks ^                          4 PEs each                               |
                      +------------------------- write-back, 8 words per cycle <----------+
```

| File | Content |
| --- | --- |
| [accelerator.sv](accelerator.sv) | Top level: configuration, layer sequence, connections, logits. The interface is described in its header |
| [compute_array.sv](compute_array.sv) | Loop control, weight memory, operand routing, DSP cells, partial sums |
| [feature_memory.sv](feature_memory.sv) | All feature maps in 30 block RAM banks; any window per cycle |
| [threshold_unit.sv](threshold_unit.sv) | Folded BatchNorm and ReLU as a binary search: 4 compares instead of 15 |
| [pooling.sv](pooling.sv), [write_back.sv](write_back.sv) | 2 x 2 maximum; results and pixels to the banks |
| [generate.py](generate.py) | Tables, wiring, memory contents and golden vectors from the plan |
| [run.py](run.py), [vivado/](vivado), [tb/](tb) | Commands, Vivado flow, testbenches |

DSP cells, accumulators, loop control and weight memory come unchanged from [experiments/synthesis](../experiments/synthesis/README.md).

## Fit to the XCZU9EG

- One DSP48E2 computes four W4A4 products; nine DSPs add in their cascade, and 11-bit fields hold +-945 without overflow. 1,152 of 2,520 DSPs.
- One port reads and one port writes each feature bank, as block RAM offers. Conv2's map has a 4-word gap per channel group, so that the
  eight words of a write cycle always fall in different banks.
- The binary search trades 11 of 15 comparators for four pipeline stages, because thresholds were the largest LUT block of the estimate.
- The chip has no URAM; weights use 57 block RAMs for their 4,096-bit port.

`run.py` compares every result with AMD's guideline (70% LUT, 50% FF, 80% BRAM and DSP) and warns if the DSP count differs from 1,152.

## Run

```bash
python3 rtl_v2/run.py simulate        # Verilator 5; about 35 s on four cores
python3 rtl_v2/run.py package         # dist/rtl_v2.tar.gz for the Vivado machine
```

On the machine with Vivado 2026.2, a licence for the part and Python 3.11 or later:

```bash
sha256sum -c rtl_v2.tar.gz.sha256 && tar -xzf rtl_v2.tar.gz && cd rtl_v2_package
source <Vivado 2026.2>/settings64.sh
python3 rtl_v2/run.py size            # synthesis only: does it fit?
python3 rtl_v2/run.py synth           # place and route at 4 ns; suggests a --period if timing fails
python3 rtl_v2/run.py power           # routed netlist with real images, then power
python3 rtl_v2/run.py report          # results/rtl_v2/4ns/results.json
```

Use the same `--period` for `synth`, `power` and `report`. Return `results/rtl_v2/`.

## Verification

| Check | Result |
| --- | --- |
| Test images 0-15, back to back | All 459,936 sums, 42,720 buffer words (borders included) and 160 logits match the exported golden values |
| Random pauses in the pixel stream; reset at seven points of an image | Pass |
| Threshold unit, 19,995 random and corner cases, both slope signs | Pass. The trained network has positive slopes only |
| Write addresses of all layers | `tests/test_rtl_v2.py` |

[simulation.json](../results/rtl_v2/simulation.json) holds the cycle counts. The bench loads only weights, thresholds and pixels.

## Limits

- Simulated with Verilator only. The Tcl was run against stubs, not in Vivado.
- The layer registers of the array have a four-cycle timing exception: they change at least six cycles before `start_i`.
- The feature-map borders rely on block RAM starting at zero, which the bitstream provides.
- Implementation is out of context: no processor system, AXI or board I/O. The host must supply up to 48 bits per cycle.
