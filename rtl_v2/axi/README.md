# RTL V2 with its path to external memory

`accelerator_dma` surrounds the unchanged accelerator of [`rtl_v2/`](../README.md) with an AXI DMA, so that network, images and results move between external memory and the
chip without the host. The core and its own results in [`results/rtl_v2`](../../results/rtl_v2) are not touched.

```text
memory --AXI4 64 bit--> AXI DMA --> one-image FIFO --> stream_adapter --> accelerator (rtl_v2)
memory <--AXI4 64 bit-- AXI DMA <-- result FIFO <------ stream_adapter <------ |
host ---AXI4-Lite-----> AXI DMA registers
```

| File | Content |
| --- | --- |
| `accelerator_dma.sv` | Top: Vivado's AXI DMA (simple mode, no scatter-gather), adapter and core on one 250 MHz clock |
| `stream_adapter.sv` | Packets to configuration writes and pixels; results to records; admission of images; counters |
| `stream_fifo.sv` | Block RAM FIFO for one image, and the result FIFO |
| `tb/tb_accelerator_dma.sv` | Driver, memory model and golden check, memory to memory; also runs on the routed netlist |
| `run.py`, `vivado/` | DMA generation, simulation cases, staged implementation, netlist check and power |

## Data movement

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

## Results

Vivado 2026.2, `xczu9eg-ffvb1156-2-e`, 250 MHz. Cycles come from simulation of the RTL with the real AXI DMA and a memory model
([simulation.json](../../results/rtl_v2_axi/simulation.json)); timing, resources and power are post-route, out of context
([results.json](../../results/rtl_v2_axi/results.json)). In every case all logits match the golden values.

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

### Overlap and residency

| Case | Cycles between images | Images per second | Effect |
| --- | ---: | ---: | --- |
| Network resident, loading overlaps computation | 1,078 | 231,911 | reference |
| Next image requested only after the previous result | 1,587 | 157,530 | overlap gives 1.47 times the throughput |
| Network loaded again before every image | 31,424 | 7,956 | residency gives 29 times the throughput |

The network is 239 KB, 58 times an image, and loads in 29,913 cycles (0.120 ms) once per power-up. Power was recorded for the reference case only.

### Memory bandwidth and latency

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

### Verification

| Check | Result |
| --- | --- |
| 16 images, constant memory rate | 1,078 cycles between images; the core never waits for pixels |
| 16 images, random stalls on the memory channels | 1,078 cycles between images |
| 64 images, output blocked for 80,000 cycles | Input stops when the result buffers are full; no result is lost. The average interval of this case includes the block |
| Bandwidth, latency, overlap and reload cases above | Pass |
| Routed netlist, 6 images, with golden check | Pass; same interval; 99% of nets matched for power, confidence High |

## Limits

- The memory is a model with a set rate, latency and random stalls, not a DDR4 controller with refresh and other traffic.
- Out of context: no processor system, interconnect or board run. The bench, not software, writes the DMA registers.
- The routed netlist is simulated without delays; timing comes from static analysis.
- One clock drives the DMA and the core. Images use 48 of 64 bits per beat.

## Run

```bash
source <Vivado 2026.2>/settings64.sh
python3 rtl_v2/axi/run.py build --build <directory with 10 GB>
python3 rtl_v2/axi/run.py simulate --build <directory>
python3 rtl_v2/axi/run.py synth --build <directory>   # stages; --from place resumes
python3 rtl_v2/axi/run.py power --build <directory>
python3 rtl_v2/axi/run.py report
```
