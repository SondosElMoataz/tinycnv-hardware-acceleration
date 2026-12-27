<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes start new experiment with AXI DMA, FIFO ... make sure AXI DMA and fifo simulated as same as chip" -->
# 14 — Memory interface: DDR → AXI DMA → FIFO → layer pipeline → DDR

Experiment 12's pipeline takes 4 pixels (96 bits) every cycle from the testbench. Here the images come from DDR and the
logits go back to DDR, through the processor system (PS) of the ZU9EG:

```text
DDR ─ PS S_AXI_HP0_FPD (128 b) ─ SmartConnect ─ AXI DMA MM2S ─ AXIS data FIFO (512 × 128 b) ─ stream_in ─┐
                                                                                                        pipeline
DDR ─ PS S_AXI_HP0_FPD ───────── SmartConnect ─ AXI DMA S2MM ─ AXIS data FIFO (16 × 128 b) ─ stream_out ┘
PS M_AXI_HPM0_FPD ─ SmartConnect ─ AXI DMA registers (software starts both transfers)
```

| Part | What it is |
|---|---|
| PS, DMA, FIFOs, SmartConnects, reset | AMD IP (`vivado/memsys.tcl`): the same RTL in simulation as on the chip |
| DDR in simulation | Zynq UltraScale+ PS VIP: DDR memory model behind HP0, read latency profile best/average/worst/random (38/125/130 cycles) |
| `rtl/stream_adapter.sv` | `stream_in`: 192 words of 128 bits = one image, 3 words cut into 4 pixel words every 4 cycles; a frame carries an image only if all of it is in the FIFO, otherwise it is a bubble. `stream_out`: logits as 2 words, TLAST on the last image |
| Pipeline | experiment 12 unchanged: its routed netlist in simulation (the RTL grew xsim's elaboration past 11 GB of the machine's 14 GB), its stage checkpoints in implementation |

`bd` alone (2026-12-27): the block design builds and validates; pl_clk0 249.997 MHz from the IOPLL (the default
source gave 213.3 MHz); the DMA sees DDR low at 0x0 (2 GB), its registers at 0xA000_0000.

Need: 3,072 B per 256 cycles = 12 B/cycle = 3.0 GB/s at 250 MHz. HP0 at 128 bits gives at most 16 B/cycle (4.0 GB/s).

```bash
source ~/tools/Xilinx/2026.2/Vivado/settings64.sh
uv run --locked --extra cpu python experiments/14-memory-interface/run.py experiments/14-memory-interface/config.yaml generate sim
uv run --locked --extra cpu python experiments/14-memory-interface/run.py experiments/14-memory-interface/config.yaml implement
```

Burst sweep: `config2.yaml` (16 beats) and `config3.yaml` (64 beats) against `config.yaml` (256), same commands.

`sim` reports bubble frames, FIFO underruns, the interval between images and the latency from the DMA start;
`implement` places and routes the whole chip, writes the bitstream and `system.xsa`, and reports timing, resources and
vectorless power (`results/`). `sw/main.c` is the bare-metal program for a board (same register writes as the
testbench; not run on a board).

Limits: the VIP's DDR is a latency model, not the DDR4 controller; no board preset (no ZCU102 board files
installed), so the PS uses its default DDR settings; DDR4 chip power is outside the FPGA and not in `report_power`.

## Results (2026-12-27, Vivado 2026.2 xsim, `config.yaml`: burst 256, random HP0 latency, `results/sim.txt`)

The pipeline RTL and experiment 12's routed netlist both grew xelab past the machine's 14 GB together with the AMD
IP, so `pipeline_sim: standin` simulates the pipeline as `tb/pipeline_standin.sv`: same ports and timing, checks every
input byte against the DDR file, gives the image's expected logits (the pipeline itself: experiment 12, all 10,000
images). All AMD IP is real.

| | Measured |
|---|---|
| Images / logits written to DDR over HP0 | 16 / 16, all logits match (32 write beats) |
| Input bytes | all correct, in order |
| Empty frames / FIFO underruns | 0 / 0 |
| Interval | 256.0 cycles: 976.6k images/s at 249.997 MHz, no throughput lost to DDR |
| HP0 traffic | 12 read bursts of 256 beats (49,152 B), 1 write burst of 32 beats |
| DMA start to first frame / first logits | 628 / 1,269 cycles (2.5 / 5.1 µs); pipeline alone 640 cycles |

Not working in the bench: the DMA status reads give 0 (the bench then waits for its timeout) and the VIP's DDR
back-door `read_mem` returns X, so the logits are checked on the HP0 write channel instead.
