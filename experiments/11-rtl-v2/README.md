<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "for 11 I want you to pull branch rtl-v2-accelerator dont let documents change just the last 4 commits where files changed (FINN, RTL, etc...) and run it in Vivado (dont copy files just change it in expr11/README.md and write results inside expr11)" -->
# 11 — RTL V2 accelerator (branch `rtl-v2-accelerator`) in Vivado

The branch's code is used where it lives; nothing is copied into this folder.

## What was taken from the branch

The files added or changed by its 4 commits (82f81e7, 996cb0a, 7c0c7e9, a05d710), checked out with
`git checkout origin/rtl-v2-accelerator -- <files>`, **without** documents (`*.md`, `docs/`), the branch's results
(`results/`) and tests (`tests/`, `finn/tests/`): 789 files.

| Path | What |
|---|---|
| `rtl_v2/` | the 16x8x36 accelerator (16x8 PEs, 36 W4A4 multipliers each, 1,152 DSPs), generator, Vivado flow |
| `experiments/synthesis/` | DSP cells, accumulators, loop nest, weight store used by `rtl_v2/` |
| `optional/rtl_v2_lowmem/` | the same Vivado flow split into stages, for 16 GB machines |
| `finn/` | FINN flow and foldings matched to RTL V2 |
| `timeloop/arch, constraints, prob, mapper, scripts, *.toml` | the branch's design-space exploration |
| `analysis/benchmark_table.py` | benchmark table |
| `.gitignore`, `timeloop/scripts/run.sh` | the only existing files changed |

`results/rtl_v2` and `results/rtl_v2_lowmem` are links to `results/` here, so the branch's scripts write into this folder unchanged.

## Run

```bash
bash experiments/11-rtl-v2/run.sh
```

Verilator simulation of 16 golden images, then synthesis, placement and routing at 4 ns (250 MHz) with the
low-memory flow, then power from the routed netlist on real images.

## Results

Run on 2026-12-26, Vivado 2026.2, low-memory flow (2 threads), 4 ns. Full numbers in
[results/rtl_v2/4ns/results.json](results/rtl_v2/4ns/results.json), log in `results/run.log`.

| | Value |
|---|---|
| Verilator | 16 images, 459,936 sums and 160 logits match; pauses and 7 reset points pass |
| Timing at 250 MHz | setup +0.107 ns, hold +0.019 ns, 0 routing errors |
| Cycles between images / first pixel to logits | 1,078 / 1,584 |
| Layer cycles (Conv1/2/3/FC1/FC2) | 298 / 298 / 298 / 102 / 31 |
| Steady-state throughput | **231,911 images/s** |
| Batch-1 latency | 6.34 µs (157,828 images/s) |
| LUT / FF / BRAM36 / DSP | 32,966 (12 %) / 28,765 (5 %) / 72 (8 %) / 1,152 (46 %) |
| Power total / dynamic (routed netlist, real images, 99 % nets matched) | 3.19 W / 2.56 W |
| Energy per image, steady state | 13.8 µJ (417 GOPS/W) |

Every number matches the branch's own results: the run reproduces them on this machine.

## Compared with experiments 08 and 09 (Timeloop and synthesis estimates, 100 MHz)

| | Images/s | Clock | DSP | LUT | Evidence |
|---|---|---|---|---|---|
| RTL V2 (this run) | 232k | 250 MHz | 1,152 | 33k | post-route + power |
| Exp 08, DSP layer pipeline | 260k | 100 MHz | 2,368 | ~92k | Timeloop + LUT model |
| Exp 09, DSP + weights-wired LUT layers | 781k | 100 MHz | 2,496 | ~183k | Timeloop + synthesis |

RTL V2 runs all layers on one array in turn (1,078 cycles per image); experiments 08–09 pipeline the layers
with an array per layer, but only at 100 MHz and without placement and routing.

<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "update main with the experiment documentation, verified results, comparison tables and references to the implementation commit" -->
## Memory interface

`accelerator_dma` surrounds the unchanged accelerator with Vivado's AXI DMA, so that network, images and results move between external memory and the chip without the host.

**The implementation is not on this branch.** It is commit `dca2e67` of `rtl-v2-accelerator`, directory `rtl_v2/axi/`: RTL, testbench, Vivado flow and run commands
(`git show dca2e67:rtl_v2/axi/README.md`). The core RTL in `rtl_v2/` is the same on both branches. The results here are copies of `results/rtl_v2_axi/` of that commit; `results/rtl_v2_axi` is a link to them.

```text
memory --AXI4 64 bit--> AXI DMA --> one-image FIFO --> stream_adapter --> accelerator (rtl_v2)
memory <--AXI4 64 bit-- AXI DMA <-- result FIFO <------ stream_adapter <------ |
host ---AXI4-Lite-----> AXI DMA registers
```

### Data movement

| Question | Answer |
| --- | --- |
| Minimized | Weights, thresholds and all feature maps stay on the chip. An image moves 4 KB in (512 beats) and 32 bytes out |
| Compressed | Weights and activations are 4-bit. Pixels are not compressed; a 48-bit pixel pair takes a 64-bit beat, which costs 33% more traffic and saves a width converter |
| Overlapped | The next image is loaded while the current one is computed, in the memory cycles that write-back leaves free |
| Pipelined | The FIFO holds one image and the DMA requests bursts ahead, so memory latency is hidden |
| Double-buffered | Input: FIFO and feature memory. Partial sums: two halves of the slots, one computing while the other is read |
| Serial | Loading the network, once per power-up; it waits until the accelerator is empty |

One read transfer covers a whole batch: it is a list of packets, each with a header (`stream_adapter.sv`), so the host is not involved between images. An image is admitted only if its result
has a place in the output buffer. A blocked output therefore stops the input and loses nothing.

### Interface results

Vivado 2026.2, `xczu9eg-ffvb1156-2-e`, 250 MHz. Cycles come from simulation of the RTL with the real AXI DMA and a memory model
([simulation.json](results/rtl_v2_axi/simulation.json)); timing, resources and power are post-route, out of context
([results.json](results/rtl_v2_axi/results.json)). In every case all logits match the golden values.

| | Core only | With memory interface |
| --- | ---: | ---: |
| Setup / hold slack at 4 ns | +0.107 / +0.019 ns | +0.162 / +0.023 ns |
| LUT / FF | 32,966 / 28,765 | 34,922 / 31,859 |
| BRAM36 / DSP | 72 / 1,152 | 76 / 1,152 |
| Cycles between images | 1,078 | 1,078 |
| Steady-state images per second | 231,911 | 231,911 |
| Batch-1 latency | 6.336 us, first pixel to logits | 6.808 us, first read address to last write response |
| Power, total / dynamic | 3.192 / 2.557 W | 3.256 / 2.620 W |
| Steady-state energy per image | 13.8 uJ | 14.0 uJ |

The two columns are separate placements, so small differences in slack and power also contain placement variation. Inside the complete design the DMA takes 0.031 W and
the adapter with its FIFOs 0.016 W of the dynamic power. The power excludes the external memory, its controller and the processor.

#### Overlap and residency

| Case | Cycles between images | Images per second | Effect |
| --- | ---: | ---: | --- |
| Network resident, loading overlaps computation | 1,078 | 231,911 | reference |
| Next image requested only after the previous result | 1,587 | 157,530 | overlap gives 1.47 times the throughput |
| Network loaded again before every image | 31,424 | 7,956 | residency gives 29 times the throughput |

The network is 239 KB, 58 times an image, and loads in 29,913 cycles (0.120 ms) once per power-up. Power was recorded for the reference case only.

#### Memory bandwidth and latency

The 64-bit port carries 2 GB/s at most. An image needs 512 beats per 1,078 cycles, so 47.5% of it, or 0.95 GB/s.

| Beats available | 100% | 75% | 60% | 50% | 45% | 40% | 25% |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cycles between images | 1,078 | 1,078 | 1,078 | 1,078 | 1,138 | 1,280 | 2,048 |
| Limit | compute | compute | compute | compute | memory | memory | memory |

Below the crossover the interval follows 512 / rate.

| Memory latency, cycles | 40 | 100 | 200 | 400 | 800 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cycles between images | 1,078 | 1,078 | 1,078 | 1,078 | 1,142 |

Latency up to 400 cycles (1.6 us) costs no throughput.

#### Verification

| Check | Result |
| --- | --- |
| 16 images, constant memory rate | 1,078 cycles between images; the core never waits for pixels |
| 16 images, random stalls on the memory channels | 1,078 cycles between images |
| 64 images, output blocked for 80,000 cycles | Input stops when the result buffers are full; no result is lost. The average interval of this case includes the block |
| Bandwidth, latency, overlap and reload cases above | Pass |
| Routed netlist, 6 images, with golden check | Pass; same interval; 99% of nets matched for power, confidence High |

#### Limits

- The memory is a model with a set rate, latency and random stalls, not a DDR4 controller with refresh and other traffic.
- Out of context: no processor system, interconnect or board run. The bench, not software, writes the DMA registers.
- The routed netlist is simulated without delays; timing comes from static analysis.
- One clock drives the DMA and the core. Images use 48 of 64 bits per beat.

<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "document the completed DSP packing ablation from commit f9104b3 on main, following the same approach used for the memory interface" -->
## DSP packing ablation

**The implementation is not on this branch.** It is commit `f9104b3` of `rtl-v2-accelerator`, directory `experiments/synthesis/`: `rtl/pe_group_unpacked.sv`, the run definitions `P_packing_on` and
`P_packing_off`, and the commands (`git show f9104b3:experiments/synthesis/README.md`). The packed block `pe_group.sv` is the same on both branches. The reports here are copies of that commit's:
[P_packing_on](../../results/synthesis/P_packing_on), [P_packing_off](../../results/synthesis/P_packing_off), [results.csv](../../results/synthesis/results.csv) and
[simulation.csv](../../results/synthesis/simulation.csv).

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

Experiment 12 uses the same `pe_group` with the same lanes and cascades in Conv3, with four slots instead of 16, so the block-level result applies to it too. Its other layers use no DSPs.
