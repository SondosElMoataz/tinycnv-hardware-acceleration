# TinyCNV accelerator, 16x8x36

Runs Conv1-3, FC1 and FC2 from pixels to integer logits on one output-stationary array of 16 x 8 PEs with 36 W4A4 multipliers each. It
implements the `16x8x36_fixed` design of the [exploration](../results/timeloop/open/shared_design.md). [`rtl/`](../rtl/README.md) is the
8 x 8 baseline.

**Post-route on the XCZU9EG with Vivado 2026.2, out of context** ([results.json](../results/rtl_v2/4ns/results.json)):

| | Baseline `rtl/` | RTL V2 | Ratio |
| --- | ---: | ---: | ---: |
| Cycles, first pixel to logits | 84,047 (derived) | 1,584 | 53x fewer |
| Cycles, last pixel to logits | 80,976 (derived) | 1,073 | 75x fewer |
| Cycles between images | 84,048 (derived) | 1,078 | 78x fewer |
| Clock; setup / hold slack | 100 MHz; +0.850 ns setup | 250 MHz; +0.107 / +0.019 ns | 2.5x |
| Batch-1 latency, first pixel to logits | 0.840 ms | 0.00634 ms | 133x shorter |
| Batch-1 FPS = 1000 / latency | 1,190 | 157,828 | 133x |
| Steady-state FPS | 1,190 | 231,911 | 195x |
| LUT / FF | 10,679 / 9,474 | 32,966 / 28,765 | 3.1x / 3.0x |
| BRAM36 / DSP | 15.5 / 0 | 72 / 1,152 | |
| Power, total / dynamic | 0.723 / 0.102 W | 3.192 / 2.557 W | 4.4x / 25x |
| Batch-1 energy = power x latency | 0.608 mJ | 0.0202 mJ | 30x less |
| Steady-state energy = power x interval | 0.608 mJ | 0.0138 mJ | 44x less |

Computation alone, from the start of Conv1, takes 1,070 cycles (baseline: 80,974). [comparison.md](../results/comparison.md) explains the definitions. Most of the speedup comes from
72x more multipliers. Power uses the activity of two real images in the routed netlist (99% of nets matched, confidence High). DSPs take
0.73 W, signals 0.56 W, logic 0.49 W, clocks 0.40 W and block RAM 0.39 W.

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
python3 rtl_v2/run.py power           # routed netlist with real images, then power; about 80 minutes, mostly silent
python3 rtl_v2/run.py report          # results/rtl_v2/4ns/results.json
```

Use the same `--period` for `synth`, `power` and `report`. Return `results/rtl_v2/`. `synth` starts from zero and deletes the checkpoint of an earlier run.
With 16 GB of memory use the [low-memory run](../optional/rtl_v2_lowmem/README.md) instead of `size` and `synth`. The retained results were placed and routed that way.

## Verification

| Check | Result |
| --- | --- |
| Test images 0-15, back to back | All 459,936 sums, 42,720 buffer words (borders included) and 160 logits match the exported golden values |
| Random pauses in the pixel stream; reset at seven points of an image | Pass |
| Threshold unit, 19,995 random and corner cases, both slope signs | Pass. The trained network has positive slopes only |
| Write addresses of all layers | `tests/test_rtl_v2.py` at `12b0634` on `rtl-v2-accelerator` |
| Routed netlist, three images in XSim at 4 ns | Logits match; 1,078 cycles between images |

[simulation.json](../results/rtl_v2/simulation.json) holds the cycle counts. The bench loads only weights, thresholds and pixels.

## Limits

- All 16 images and the reset cases ran on the RTL with Verilator; the routed netlist ran three images in XSim, with their logits checked.
- The [DSP packing ablation](../experiments/11-rtl-v2/README.md#dsp-packing-ablation) covers one block of four PEs, not the accelerator: a complete array with one DSP per
  product needs 4,608 DSPs and does not fit the chip.
- The layer registers of the array have a four-cycle timing exception: they change at least six cycles before `start_i`.
- The feature-map borders rely on block RAM starting at zero, which the bitstream provides.
- The results above are out of context and for the core alone: the source must supply up to 48 bits per cycle. [Experiment 11](../experiments/11-rtl-v2/README.md#memory-interface) adds the AXI DMA path to
  external memory, with its own results; neither includes a processor system or board I/O.
