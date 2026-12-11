# TinyCNV Hardware Acceleration

CMP627 — Advanced Topics in Computer Architecture, Faculty of Engineering, Cairo University

## Overview

End-to-end hardware acceleration of a quantized TinyCNV model on CIFAR-10, comparing three execution platforms:

- **GPU:** PyTorch and Brevitas.
- **Custom RTL:** Spatial accelerator designed using Verilog/SystemVerilog.
- **AMD FINN:** Automated streaming dataflow accelerator.

The project evaluates computational performance, resource utilization, memory efficiency and energy consumption using a shared W4A4 quantized model.

Architecture, numerical constraints and evaluation requirements are summarized in
[Technical requirements](docs/requirements.md), based on the
[course specification](CMP627_DNN_Hardware_Acceleration_Project.pdf).
Development workflow is defined in [AGENTS.md](AGENTS.md).
Model and quantization settings are defined in [configs/model.yaml](configs/model.yaml).

## Project Phases

1. Workload Analysis, Roofline Modeling and GPU Benchmarking.
2. Timeloop/Accelergy Exploration and Custom RTL Design.
3. AMD FINN Dataflow Compilation.
4. Comparative Evaluation and Research Paper.

## Repository Structure

| Directory | Description |
|---|---|
| `model/` | Model implementation, training and quantization |
| `analysis/` | Workload, Roofline and Amdahl's Law analysis |
| `gpu/` | GPU benchmarking and profiling |
| `artifacts/` | Model checkpoints and exported artifacts |
| `configs/` | Experiment configurations |
| `tests/` | Functional and numerical verification |
| `timeloop/` | Architectural modeling and dataflow exploration |
| `rtl/` | RTL implementation and testbenches |
| `finn/` | FINN compilation and folding configurations |
| `results/` | Experimental results and figures |
| `docs/` | Technical documentation |
| `paper/` | Research paper |

## Setup

### Prerequisites

- Python 3.12
- Git
- [uv](https://docs.astral.sh/uv/getting-started/installation/)

### CPU Environment

```bash
uv python install 3.12
uv sync --locked --extra cpu
```

### CUDA Environment

```bash
uv sync --locked --extra gpu
```

The GPU environment uses CUDA 12.6. A compatible NVIDIA GPU and driver are required.
Select exactly one extra and use the same `--extra cpu` or `--extra gpu` flag
with `uv run` commands.

### Verify Installation

```bash
uv run --locked --extra cpu python --version
uv lock --check
uv run --locked --extra cpu python -m pytest
```

After installing the GPU environment, check CUDA availability:

```bash
uv run --locked --extra gpu python -c "import torch; print(torch.cuda.is_available())"
```

FINN, Timeloop/Accelergy and Vivado are managed in separate environments.

## FP32 Model

`model.tinycnv.TinyCNV` loads the model configuration and accepts FP32 NCHW RGB
tensors in `[0, 1]`. It returns ten raw logits. Training batches must contain
at least two samples for FC1 BatchNorm; batch-one inference uses `model.eval()`.

`model.quantized.QuantTinyCNV.from_fp32(reference)` copies FP32 weights and
BatchNorm state into the W4A4 model. Quantization-aware training uses signed
4-bit weights, unsigned 4-bit hidden activations and a fixed 8-bit input
quantizer. Outputs remain FP32 scaled logits; deployment integer conversion and
model export are not implemented.

## CIFAR-10 Data

`model.data.build_cifar10_datasets` returns training, validation and test datasets.
[configs/data.yaml](configs/data.yaml) reserves 5,000 official training images
for stratified validation. The split uses the model seed; augmentation uses the
caller's PyTorch RNG. Random crops and horizontal flips apply only to training.
All splits convert RGB pixels to FP32 CHW tensors in `[0, 1]` without channel
normalization. The official test set is not used to construct the split.

Download and check the dataset explicitly:

```bash
uv run --locked --extra cpu python -m model.data --root data --download
```

Omit `--download` to use an existing local dataset. Tests use local fixtures and
do not download data.
