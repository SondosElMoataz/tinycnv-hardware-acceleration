<!-- AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "add a 'Where each design lives' table to the README ... Actually can we cut off main README like there are many things we dont need to metnion". Numbers from the paper (docs/paper/ieeeconf.tex). -->
# No Layer Left Waiting: Layer Pipelining for TinyCNV on FPGA

A W4A4 TinyCNV on CIFAR-10, run on a Tesla T4 GPU, on our own SystemVerilog accelerators and on AMD FINN, all on the
AMD Zynq UltraScale+ ZU9EG (xczu9eg-ffvb1156-2-e). Course specification: [CMP627](CMP627_DNN_Hardware_Acceleration_Project.pdf).
Paper: [docs/paper/ieeeconf.pdf](docs/paper/ieeeconf.pdf).

## Where each design lives

| Design | Code | Results | Clock | Images/s | Power (W) | µJ/image |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Generic 8×8 array (baseline) | `rtl/` | [experiments/00-baseline-8x8](experiments/00-baseline-8x8/README.md) | 100 MHz | 1.2k | 0.72 | 608 |
| Ours, layer-reused | `rtl_v2/` | [experiments/11-rtl-v2](experiments/11-rtl-v2/README.md) | 250 MHz | 232k | 3.19 | 13.8 |
| Ours, layer pipeline | `experiments/12-pipeline-rtl/rtl/` | [experiments/12-pipeline-rtl](experiments/12-pipeline-rtl/README.md) | 250 MHz | 977k | 9.12 | 9.34 |
| FINN | `finn/` | [experiments/13-finn-baseline](experiments/13-finn-baseline/README.md) | 250 / 333 MHz | 79.6k / 288k | 2.98 / 7.41 | 37.4 / 25.7 |
| GPU, FP32 batch 64 | `gpu/` | `results/` | | 77.9k | 51.6 | |

Experiments 01–10 are the Timeloop and analytical design steps that lead to the pipeline; each has its own
`experiments/NN-name/README.md`. Accuracy: FP32 83.74%, W4A4 81.53% (Brevitas), 81.62% for the integer model, which
every FPGA design matches.

## Repository

| Folder | What |
| --- | --- |
| `model/` | TinyCNV, W4A4 training, BatchNorm folding, hardware and QONNX export |
| `configs/` | Model, data, training and FPGA settings (YAML) |
| `artifacts/seed42-v1/` | Final FP32 and W4A4 checkpoints, [hardware exports](artifacts/seed42-v1/hw/README.md) |
| `analysis/`, `gpu/` | Workload, roofline and GPU benchmark |
| `timeloop/`, `experiments/` | [Timeloop models](timeloop/README.md) and the design steps 00–14 |
| `rtl/`, `rtl_v2/`, `finn/` | Baseline RTL, layer-reused RTL, FINN flow |
| `demo/` | Our two designs on CIFAR-10 in Verilator |
| `results/` | Measured results |
| `docs/` | Paper and first-milestone report |

## Setup

Python 3.12 and [uv](https://docs.astral.sh/uv/getting-started/installation/). Use `--extra gpu` (CUDA 12.6) instead of
`--extra cpu` on a GPU machine. Vivado 2026.2, Verilator, Timeloop and FINN (Docker) are installed separately.

```bash
uv sync --locked --extra cpu
uv run --locked --extra cpu python -m model.data --root data --download     # CIFAR-10
```

## Model

```bash
uv run --locked --extra gpu python -m model.train --device cuda --config configs/train.yaml --data-root data --output checkpoints/fp32
uv run --locked --extra gpu python -m model.train --device cuda --model qat --config configs/qat.yaml --data-root data --output checkpoints/w4a4 --fp32-checkpoint checkpoints/fp32/best.pt
uv run --locked --extra cpu python -m model.evaluate --device cpu --data-root data --checkpoint artifacts/seed42-v1/w4a4/best.pt --output checkpoints/w4a4-test.json
uv run --locked --extra cpu python -m model.integer_reference   # integer model accuracy
uv run --locked --extra cpu python -m model.export_hw           # .hex/.mem weights and golden vectors
uv run --locked --extra cpu python -m model.export_qonnx        # QONNX graph for FINN
```

## Demo

```bash
uv run --locked --extra cpu python -m demo.run_pipeline                  # ours, layer pipeline: first 1,000 test images
uv run --locked --extra cpu python -m demo.run_pipeline --images 10000   # all test images
uv run --locked --extra cpu python -m demo.run_reuse                     # ours, layer-reused
```

## Experiments

Each experiment is one folder, `experiments/NN-name/`, with a `README.md` (question, how to run, result) and usually a
`config.yaml`. Run from the repository root; the commands are in each README. Timeloop experiments use
`experiments/run_timeloop_expr.py`:

```bash
export PATH=~/tools/timeloop/build:$PATH LD_LIBRARY_PATH=~/tools/timeloop/build:$LD_LIBRARY_PATH
uv run --locked --extra cpu python experiments/run_timeloop_expr.py experiments/04-layer-pipeline/config.yaml
```
