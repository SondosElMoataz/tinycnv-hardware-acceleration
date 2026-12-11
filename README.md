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

## Training and Evaluation

[configs/train.yaml](configs/train.yaml) defines the seed, batch size, worker
count, optimizer and epoch schedule. SGD/AdamW and cosine/step schedules are
supported. The default recipe has not been validated for final accuracy.

Once CIFAR-10 is available, limit an invocation without changing its planned
learning-rate schedule:

```bash
uv run --locked --extra cpu python -m model.train --config configs/train.yaml --output checkpoints/fp32 --max-epochs 1
```

Resume the same run at an epoch boundary:

```bash
uv run --locked --extra cpu python -m model.train --config configs/train.yaml --output checkpoints/fp32 --resume checkpoints/fp32/last.pt --max-epochs 1
```

`best.pt` is selected only by validation accuracy; `last.pt` stores model,
optimizer, scheduler, configurations, split indices, versions and RNG states.
`history.json` records per-epoch metrics. Accuracy is a fraction; loss is the
sample-weighted mean. Training drops incomplete batches for BatchNorm, while
validation includes every sample. Test data is excluded from model selection.

For QAT, use `--model qat --fp32-checkpoint checkpoints/fp32/best.pt` and supply
the chosen fine-tuning configuration with `--config`. Resume requires the same
run directory, configurations, splits, versions and device type. Exact replay
is tested on CPU, including recreated workers; mid-epoch resume and GPU replay
are not verified. Full training remains a separate planned task.

### Lightning AI Studio: P1-M06 and P1-M07

Use a Linux x86-64 Studio with a CUDA-capable NVIDIA GPU. The locked environment
selects PyTorch 2.7.1/torchvision 0.22.1 with CUDA 12.6; these versions are listed
in the [official PyTorch matrix](https://pytorch.org/get-started/previous-versions/).
Linux CUDA dependency selection has passed a uv dry run. Runtime CUDA execution
must pass the smoke below on the chosen machine; it has not been tested locally.
No dependency changes or Lightning training framework are needed. Studio
[supports uv sync](https://studio.lightning.ai/docs/platform/build/ai-studio/modify-environment/)
and [persists its home directory](https://lightning.ai/docs/platform/build/ai-studio).

Upload this working tree (including `model/smoke.py`, `model/evaluate.py` and
`configs/qat.yaml`) or clone a revision containing it into
`/teamspace/studios/this_studio/tinycnv-hardware-acceleration`. Do not copy a
Windows `.venv`. In the Studio Bash terminal, run:

```bash
cd /teamspace/studios/this_studio/tinycnv-hardware-acceleration
uv python install 3.12
uv sync --locked --extra gpu
uv lock --check
export DATA=/teamspace/studios/this_studio/cifar10
export RUN=/teamspace/studios/this_studio/tinycnv-runs/seed42-v1
mkdir -p "$RUN"
export CUBLAS_WORKSPACE_CONFIG=:4096:8
nvidia-smi > "$RUN/nvidia-smi.txt"
uv run --locked --extra gpu python -c 'import torch; assert torch.cuda.is_available(); print(torch.__version__, torch.version.cuda, torch.backends.cudnn.version(), torch.cuda.get_device_name(0)); print(torch.ones(1, device="cuda").cpu())' > "$RUN/cuda.txt"
git rev-parse HEAD > "$RUN/revision.txt"
git diff > "$RUN/working-tree.patch"
tar --exclude=__pycache__ -czf "$RUN/source.tar.gz" README.md pyproject.toml uv.lock .python-version configs model tests docs
uv run --locked --extra gpu python -m model.data --root "$DATA" --download
uv run --locked --extra gpu python -m model.smoke --device cuda --data-root "$DATA" --output "$RUN/smoke"
```

The smoke uses 32 training and 16 validation images, batch 8, one epoch each for
FP32 and W4A4. It checks weight updates, FP32 transfer, and exact best/last
checkpoint reload; `smoke/summary.json` records results. Use a new `RUN` for a
new experiment. When reopening a terminal, restore `DATA` and `RUN` to the same
paths. Stop if CUDA checks or smoke fail. Keep Studio awake during training;
persistent files do not keep a process running through sleep.

After the smoke succeeds, start the full FP32 run (100 epochs), then QAT
(30 epochs at initial learning rate 0.001) from FP32's validation-selected best:

```bash
uv run --locked --extra gpu python -u -m model.train --device cuda --config configs/train.yaml --data-root "$DATA" --output "$RUN/fp32" > "$RUN/fp32.log" 2>&1
uv run --locked --extra gpu python -u -m model.train --device cuda --model qat --config configs/qat.yaml --data-root "$DATA" --output "$RUN/w4a4" --fp32-checkpoint "$RUN/fp32/best.pt" > "$RUN/w4a4.log" 2>&1
```

Run the QAT command only after FP32 completes successfully. These are starting
recipes, not measured accuracy results or a guarantee of 78%. Use validation for
recipe changes; reserve the official test set for final reporting. Both recipes
use seed 42, batch 64 and zero workers for portability. W4A4 runs fake
quantization with FP32 training tensors. No GPU benchmarking is performed.

For a one-epoch full-dataset trial, append `--max-epochs 1` to the FP32 command;
it preserves the 100-epoch schedule. Resume interrupted runs from their last
completed epoch (an unfinished epoch is replayed):

```bash
uv run --locked --extra gpu python -u -m model.train --device cuda --config configs/train.yaml --data-root "$DATA" --output "$RUN/fp32" --resume "$RUN/fp32/last.pt" >> "$RUN/fp32.log" 2>&1
uv run --locked --extra gpu python -u -m model.train --device cuda --model qat --config configs/qat.yaml --data-root "$DATA" --output "$RUN/w4a4" --resume "$RUN/w4a4/last.pt" >> "$RUN/w4a4.log" 2>&1
```

Resume only the affected run. Keep its source, configurations, dataset, versions
and device type unchanged; retain the same GPU model for reproducibility.
Do not pass `--fp32-checkpoint` on QAT resume. GPU replay is not yet verified.
`last.pt` includes optimizer/scheduler and RNG states; `best.pt` is selected by
validation accuracy. Each run's `history.json` contains training/validation loss,
accuracy and learning rate. Training saves these at every completed epoch.

Once both recipes and checkpoint choices are final, evaluate all 10,000 official
test images for each selected model:

```bash
uv run --locked --extra gpu python -m model.evaluate --device cuda --data-root "$DATA" --checkpoint "$RUN/fp32/best.pt" --output "$RUN/fp32/test.json"
uv run --locked --extra gpu python -m model.evaluate --device cuda --data-root "$DATA" --checkpoint "$RUN/w4a4/best.pt" --output "$RUN/w4a4/test.json"
```

Evaluation includes the final partial batch and repeats evaluation after a fresh
checkpoint load, requiring exact metrics. JSON records sample count, loss,
accuracy as a fraction, checkpoint SHA-256, software versions and whether the
78% minimum was reached. Report unsuccessful results too. Downloaded checkpoints
can also be evaluated locally by replacing `--extra gpu --device cuda` with
`--extra cpu --device cpu`; numerical results across devices may differ.

After training/evaluation processes finish, package the run in Studio:

```bash
tar -czf "$RUN.tar.gz" -C "$(dirname "$RUN")" "$(basename "$RUN")"
sha256sum "$RUN.tar.gz"
```

Download `seed42-v1.tar.gz` through the Studio file browser and verify its hash
locally in PowerShell with `Get-FileHash .\seed42-v1.tar.gz -Algorithm SHA256`.
Extract with `tar -xzf .\seed42-v1.tar.gz`. The archive contains both best/last
checkpoints, histories, final metrics, smoke evidence, logs and source snapshot;
datasets and environments are excluded. Keep it before deleting the Studio.
Checkpoints and datasets remain excluded from Git; final artifact handoff is
still P1-M08.
