<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "can you see if there are better ways online to run FINN ? also can we make it exper folder 13-finn-baseline" -->
# 13 — FINN baseline

Phase 3 of the course: compile the same W4A4 QONNX model (`artifacts/seed42-v1/qonnx/tinycnv_w4a4.onnx`) with FINN
and implement it on the same xczu9eg-ffvb1156-2-e. The flow is the branch's `finn/` (brought in by experiment 11);
nothing is copied here. `run.py` calls `finn/run.sh` with the settings of `config.yaml`, and results go to
`results/<config>/`.

Configurations: `config.yaml` runs `v2_throughput`; `config2.yaml` runs `e12_max` (FINN's fastest folding, for the
comparison with experiment 12). `v2_throughput` is (`finn/configs/v2_throughput/folding.json`, 4 ns), the folding matched to RTL V2's
interval. The branch's analytical estimate: 1,158 cycles per image, 215,890 images/s, 74k LUT, 723 DSP, 8 BRAM36.

## Run

Docker must work in WSL (Docker Desktop → Settings → Resources → WSL Integration → Ubuntu-24.04).

```bash
uv run --locked --extra cpu python experiments/13-finn-baseline/run.py experiments/13-finn-baseline/config.yaml setup   # check, fetch, image, toolcheck
uv run --locked --extra cpu python experiments/13-finn-baseline/run.py experiments/13-finn-baseline/config.yaml build   # estimate .. report
uv run --locked --extra cpu python experiments/13-finn-baseline/run.py experiments/13-finn-baseline/config2.yaml build implement debug power
```

`implement` places and routes, `debug` compares every stream of the RTL and the netlist on one frame
(`debug/compare.txt`), `power` simulates the routed netlist and reports power. `fetch` applies `finn/patches/*.patch`
to the FINN clone in `build/finn/src` (a one-word weight memory keeps its contents). `docker_tag` in the config pins
the built image.

Each stage resumes from its last checkpoint. One job at a time; Vivado runs one process per
stage (synthesis, placement, routing, reports), so memory is released in between.

The FINN image must match the pinned FINN v1.0.0-alpha (`setup` builds it). An image of a newer FINN dev
(`~/tools/finn`, `v1.0.0-alpha-pre_dotp`) fails in the estimate: its onnx has no `onnx.mapping`. After switching
images, delete `build/finn/src/finn_xsi/xsi.so`; it is built for the image's Python.

## Results

### `e12_max` estimate (`build/finn/e12_max/estimate/report/`)

| Layer | Cycles per image |
|---|---|
| FMPadding 0 / ConvolutionInputGenerator 0 (Conv1 input, 34 x 34 padded, 1 pixel per cycle) | 1,156 / **1,158** |
| ConvolutionInputGenerator 1 | 1,090 |
| MVAU 0-3, Thresholding 0-2, Pool 0 | 1,024 |
| MVAU 4 (FC2) | 640 |

1,158 cycles per image: **215,889 images/s** at 4 ns. FINN's input generator takes one pixel (all 3 channels) per
cycle, so the padded 34 x 34 image sets the floor. Speeding up the MVAUs does not help: `v2_throughput` is also at
1,158. Experiment 12 takes 256 cycles per image (976,563 images/s), **4.5x** FINN's fastest folding.

### `e12_max` hardware (`build/finn/e12_max/hardware/report/rtlsim_performance.json`)

The stitched IP was simulated on 10 images: verification passed both in C++ simulation and in the stitched-IP RTL
simulation. Measured interval **1,157 cycles** (216,076 images/s at 250 MHz), latency 3,217 cycles (12.9 µs). This
matches the estimate. Hardware generation, including FIFO sizing, took 29 min.

### `e12_max` post-route (`build/finn/e12_max/impl/`)

| | |
|---|---|
| Clock | 250 MHz, WNS +0.699 ns, WHS +0.005 ns |
| LUT / FF / DSP / BRAM36 | 60,088 / 120,932 / 755 / 11.5 |
| Power (2 frames, 100% nets matched, High) | 5.705 W (5.054 dynamic, 0.651 static) |
| Energy | 26.4 µJ/img |

The routed netlist passes the stream bench; on one frame every layer output and the logits match the RTL.
