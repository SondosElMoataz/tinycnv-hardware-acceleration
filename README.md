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
| [`rtl/`](rtl/README.md) | SystemVerilog accelerator, host interface and checkpoint-based simulation |
| [`rtl_v2/`](rtl_v2/README.md) | Accelerator derived from the dataflow exploration: 4,608 multipliers in 1,152 DSPs |
| [`finn/`](finn/README.md) | FINN compilation, folding configurations and local setup |
| `results/` | Experimental results and figures |
| [`experiments/synthesis/`](experiments/synthesis/README.md) | Vivado experiments on DSP packing and array size, and the RTL modules `rtl_v2/` shares |
| [`optional/`](optional/rtl_v2_lowmem/README.md) | Vivado run in stages for machines with little memory |
| `docs/` | Technical documentation |
| `paper/` | Research paper |

## Status and results

| Workstream | Status | Evidence |
| --- | --- | --- |
| Model, integer reference, `.hex` and QONNX exports | Done | [Results](results/seed42-v1), [artifacts](artifacts/seed42-v1) |
| Workload analysis, Roofline, GPU benchmark | Done | [Report](docs/first-milestone/first_milestone_report.pdf), [GPU results](results/gpu) |
| Baseline RTL, 8x8 array | Done, measured | [results/rtl](results/rtl) |
| RTL V2, 16x8x36 array with DSP packing | Done, measured; [DSP packing ablation](experiments/synthesis/README.md#dsp-packing-ablation) done on one block | [results/rtl_v2](results/rtl_v2/4ns/results.json) |
| RTL V2 with its AXI DMA memory interface | Done, routed and simulated memory to memory; memory is a model | [Data movement and results](rtl_v2/axi/README.md#results) |
| Dataflow exploration | Dataflow settled; array size open between two designs | [Calibration](results/timeloop/explore/calibration.md) |
| FINN accelerator | Two designs routed, verified and measured | [Results](finn/README.md#implemented-designs), [plan](docs/FINN_PLAN.md) |
| Three-way comparison | Done | [results/comparison.md](results/comparison.md) |
| Paper, demo | Not started | [Specification audit](docs/PLAN.md#specification-audit) |

### Measured comparison

Batch 1, as the course table defines it. RTL latency runs from the **first pixel to the logits**, starting idle.

| Metric | GPU FP32 | GPU W4A4 (simulated) | Baseline RTL | RTL V2 | FINN `v2_resources` | FINN `v2_throughput_optimized` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Top-1 accuracy | 83.74% | 81.63% | 81.62% | 81.62% | 81.62% | 81.62% |
| Clock | 1,590 MHz boost | 1,590 MHz boost | 100 MHz (Fmax 109) | 250 MHz (Fmax 257) | 250 MHz (Fmax 297) | 333 MHz (Fmax 386) |
| Latency | 0.561 ms | 10.3 ms | 0.840 ms | **0.00634 ms** | 0.0273 ms | 0.00669 ms |
| FPS (GPU measured; RTL 1000 / latency; FINN pipeline interval) | 1,627 | 96.9 | 1,190 | 157,828 | 79,567 | **288,101** |
| Power | 28.7 W | 30.8 W | 0.723 W | 3.19 W | 2.98 W | 7.41 W |
| Energy = power x latency | 16.1 mJ | 316 mJ | 0.608 mJ | **0.0202 mJ** | 0.0812 mJ | 0.0496 mJ |
| GOPS/W | 0.357 | 0.0182 | 9.44 | **284** | 70.6 | 116 |
| LUT / FF; GPU: VRAM | 132 MiB | 133 MiB | 3.9% / 1.7% | 12.0% / 5.2% | 9.0% / 7.7% | 21.6% / 19.5% |
| BRAM / DSP; GPU: busy | 29% | 19% | 1.7% / 0% | 7.9% / 45.7% | 1.9% / 10.1% | 1.2% / 30.6% |

Steady state, with images following each other without a pause:

| Metric | GPU FP32, batch 64 | Baseline RTL | RTL V2 | FINN `v2_resources` | FINN `v2_throughput_optimized` |
| --- | ---: | ---: | ---: | ---: | ---: |
| FPS | 77,853 | 1,190 | 231,911 | 79,567 | **288,101** |
| Energy = power / FPS | 0.663 mJ | 0.608 mJ | **0.0138 mJ** | 0.0374 mJ | 0.0257 mJ |

- **Input transfer:** GPU images are already in GPU memory. The closest RTL figure is last pixel to logits: 0.810 ms and 0.00429 ms.
- **Power boundary:** the GPU (Tesla T4) figure is board power with memory and cooling; the RTL figure is chip power from Vivado, post-route, with activity of real
  images. The RTL V2 column is the core alone, out of context, taking 48 bits per cycle. [With its AXI DMA](rtl_v2/axi/README.md#results) it keeps
  its throughput and takes 3.256 W, still without processor system and off-chip memory.
- **RTL V2 and FINN batch-1 energy** uses power recorded while streaming and probably overstates a single image.
- **FINN FPS** is that of the filled pipeline in both tables; compare it with the steady state of RTL V2.

[results/comparison.md](results/comparison.md) has RTL V2 with its memory interface, batch 64 of both models, every latency definition and the basis of each figure. `python3 -m analysis.benchmark_table` generates it.

**Labels used in this repository:** *measured* means GPU timing, RTL simulation or a post-route report. Cycles, resources and energy from Timeloop or
`fpga_model.py`, every number in `results/finn/estimates/` and in the `analytical_estimate/` directories, and `results/rtl_v2/4ns_size/` (synthesis only) are *estimates*.

## Reproduce from a fresh clone

Run everything from the repository root after the [setup](#setup). No path has to be edited.

| Experiment | Command | Needs | Time |
| --- | --- | --- | --- |
| Tests | `uv run --locked --extra cpu python -m pytest` | - | under a minute |
| Baseline RTL | [rtl/README.md](rtl/README.md#reproduce-verification) | Verilator 5, Icarus Verilog, CIFAR-10 | minutes |
| RTL V2 simulation | `python3 rtl_v2/run.py simulate` | Verilator 5, C++ compiler | about 1 minute |
| RTL V2 on the FPGA | [rtl_v2/README.md](rtl_v2/README.md#run) | Vivado 2026.2, licence | about 2.5 hours |
| The same with 16 GB of memory | [optional/rtl_v2_lowmem](optional/rtl_v2_lowmem/README.md) | Vivado 2026.2, licence | about 1 hour without power |
| RTL V2 with its memory interface | [rtl_v2/axi/README.md](rtl_v2/axi/README.md#run) | Vivado 2026.2, licence | about 3 hours, plus simulations |
| DSP packing and array alternatives | [experiments/synthesis](experiments/synthesis/README.md) | Vivado 2026.2, licence | not measured |
| Exploration, analytical part | `uv run --locked --extra cpu python timeloop/scripts/explore.py screen` | - | under 5 minutes |
| Exploration against measurements | `uv run --locked --extra cpu python timeloop/scripts/calibrate.py` | - | 30 seconds after the screen |
| Exploration, Timeloop runs | `uv run --locked --extra cpu python timeloop/scripts/explore.py` | [Timeloop v3.0.3](timeloop/README.md#running) | about 45 seconds per run |
| GPU benchmark | `uv run --locked --extra gpu python -m gpu.benchmark --power nvml --output results/gpu/nvml-new` | CUDA GPU, CIFAR-10 | about 10 minutes |
| FINN | [finn/README.md](finn/README.md#command-sequence) | Docker, Vivado and Vitis 2026.2 | about 3 hours for `v2_resources` |

On the Vivado machine set `XILINXD_LICENSE_FILE` and source `settings64.sh` in every new terminal. Licences and checkpoints (`*.lic`, `*.dcp`) are ignored by Git.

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
quantizer. Outputs remain FP32 scaled logits; `model.integer_reference` holds the
integer-only model and `model.export_hw` and `model.export_qonnx` the exports.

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
supported. Measured results for the seed-42 recipe are recorded below.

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
are not verified.

### Measured Phase 1 results and artifact handoff

The imported Lightning AI Studio run `seed42-v1` completed 100 FP32 epochs and
30 W4A4 QAT epochs on a Tesla T4 (15,360 MiB), seed 42, batch 64. Checkpoints
were selected by accuracy on 5,000 validation images; final evaluation used all
10,000 official CIFAR-10 test images. Training drops eight images per epoch to
keep complete batches. No test data was used by the training engine.

| Model | Selected epoch | Validation accuracy | Test accuracy | Test loss |
| --- | ---: | ---: | ---: | ---: |
| FP32 | 89 / 100 | 84.50% | 83.74% | 0.477862 |
| W4A4 QAT | 30 / 30 | 82.08% | 81.53% | 0.552069 |

W4A4 exceeds the 78% test minimum by 3.53 percentage points, with a 2.21-point
drop from FP32. These results describe Brevitas fake quantization and FP32
logits, not native integer execution or deployment equivalence.

- Final references: [FP32 checkpoint](artifacts/seed42-v1/fp32/best.pt),
  [W4A4 checkpoint](artifacts/seed42-v1/w4a4/best.pt),
  [SHA-256 manifest](artifacts/seed42-v1/SHA256SUMS), and
  [consumer metadata](artifacts/seed42-v1/metadata.json).
- Original evidence: [GPU FP32 evaluation](results/seed42-v1/originals/fp32/test.json),
  [GPU W4A4 evaluation](results/seed42-v1/originals/w4a4/test.json), configurations,
  histories, logs, environment and CUDA smoke results under
  [originals](results/seed42-v1/originals). These files retain their original bytes.
- Learning curves: [FP32](results/seed42-v1/fp32-learning-curves.png) and
  [W4A4](results/seed42-v1/w4a4-learning-curves.png). Dotted lines identify the
  first epoch with maximum validation accuracy; curves are unsmoothed.
- [Import verification](results/seed42-v1/import-verification.json) records the
  archive hash, all eight verified checkpoint hashes, selected epochs and labels.
  Only the two final selected checkpoints are tracked; the original downloaded
  archive preserves last/smoke checkpoints locally.

Recorded environment: Python 3.12.13, PyTorch 2.7.1+cu126, torchvision
0.22.1+cu126, Brevitas 0.13.4, NumPy 2.5.5, NVIDIA driver 595.91.07 and
cuDNN package 9.5.1.17. NVIDIA-SMI reports driver CUDA capability 13.2; the
PyTorch wheel uses CUDA 12.6. Recorded source revision:
`64deef6cbcbb6f4e61283e4f460a9df6a8894a5b`. Archived configurations agree with
the checkpoint configurations. The archive lacks a source snapshot, dirty-tree
patch and exact command log; the following training commands are reproduction
instructions, not a recovered invocation log. QAT's initialization checkpoint
hash is not embedded in its checkpoint. A recovered Studio shell-history excerpt,
[training-commands.txt](results/seed42-v1/originals/training-commands.txt),
shows QAT used `--fp32-checkpoint "$RUN/fp32/best.pt"`, and the post-training
[checksum manifest](results/seed42-v1/originals/checkpoints.sha256) records that
file as the retained FP32 `best.pt` (`1af3f822…5903`). The manifest was written
after training, not before QAT; see [PLAN.md](docs/PLAN.md) for the supporting
evidence. GPU resume replay is unverified.

Inputs are NCHW FP32 RGB in `[0, 1]`, derived from uint8 pixels divided by 255,
without channel normalization. Metadata records architecture, quantizers and
class-index order. From the repository root, load both final references without
training (Bash):

```bash
uv python install 3.12
uv sync --locked --extra cpu
uv run --locked --extra cpu python - <<'PY'
import torch
from model.tinycnv import TinyCNV
from model.quantized import QuantTinyCNV

for name in ("fp32", "w4a4"):
    checkpoint = torch.load(f"artifacts/seed42-v1/{name}/best.pt", map_location="cpu", weights_only=True)
    model_class = {"TinyCNV": TinyCNV, "QuantTinyCNV": QuantTinyCNV}[checkpoint["model_class"]]
    model = model_class(checkpoint["model_config"])
    model.load_state_dict(checkpoint["model"], strict=True)
    model.eval()
    print(name, type(model).__name__, "loaded", "epoch", checkpoint["epoch"])
PY
```

Verify retained checkpoint bytes in a Linux terminal and regenerate curves:

```bash
(cd artifacts/seed42-v1 && sha256sum -c SHA256SUMS)
(cd results/seed42-v1 && sha256sum -c originals.sha256)
uv run --locked --extra cpu python -m model.plot_history --history results/seed42-v1/originals/fp32/history.json --output results/seed42-v1/fp32-learning-curves.png
uv run --locked --extra cpu python -m model.plot_history --history results/seed42-v1/originals/w4a4/history.json --output results/seed42-v1/w4a4-learning-curves.png
```

To evaluate both retained checkpoints locally (inference only):

```bash
uv run --locked --extra cpu python -m model.data --root data --download
for name in fp32 w4a4; do
  uv run --locked --extra cpu python -m model.evaluate --device cpu --data-root data \
    --checkpoint "artifacts/seed42-v1/$name/best.pt" \
    --output "checkpoints/seed42-v1-$name-local-test.json" || break
done
```

Success means both models load strictly (epochs 89 and 30) and each evaluation
reports 10,000 samples and `reload_exact: true`. Use fresh output filenames for
repeats. Device-dependent floating-point losses
and predictions may differ from original GPU reports. Local CPU re-evaluation
on all 10,000 images measured [FP32 83.74%](results/seed42-v1/fp32-cpu-test.json)
and [W4A4 81.57%](results/seed42-v1/w4a4-cpu-test.json); W4A4 differs from CUDA
by four correctly classified images. Each CPU report reproduced its metrics
exactly after reload. Original CUDA results remain the reported experiment;
cross-device numerical equivalence is not claimed.

BatchNorm folding and the hardware exports are complete
([H01–H04](docs/PLAN.md#model-to-hardware-handoff)). The integer-only model
reaches [81.62%](results/seed42-v1/integer-test.json) on the test set.

```bash
uv run --locked --extra cpu python -m model.integer_reference   # integer accuracy
uv run --locked --extra cpu python -m model.export_hw           # .hex/.mem and golden vectors
uv run --locked --extra cpu python -m model.export_qonnx        # QONNX graph for FINN
```

Outputs go to [artifacts/seed42-v1/hw](artifacts/seed42-v1/hw/README.md) and
`artifacts/seed42-v1/qonnx`.

### BatchNorm folding reference

`model.folding` implements H01: frozen BatchNorm folding into per-channel affine
coefficients and integer activation thresholds, preserving the learned W4 codes.
The [arithmetic contract](docs/requirements.md#batchnorm-folding-reference-h01)
defines half-code ties, saturation, negative/zero slopes and accumulator bounds.
Reproduce the CPU audit without training or modifying checkpoints:

```bash
uv run --locked --extra cpu python -m model.folding --checkpoint artifacts/seed42-v1/w4a4/best.pt --data-root data --samples 16 --output checkpoints/bn-folding-local.json
```

Use existing CIFAR-10 data and a fresh output filename. The retained
[audit](results/seed42-v1/bn-folding.json) compares all four BatchNorm stages
independently on the first 16 validation images: 459,776 activation codes, zero
disagreements, maximum pre-activation error 2.4e-6. Each stage receives Brevitas
inputs; this is not full integer-only network inference, an accuracy evaluation,
or a proof of equivalence on every input. Threshold application is integer-only;
the offline compiler uses floating point. Serialized hardware formats remain open.

### Lightning AI Studio: P1-M06 and P1-M07

Use a Linux x86-64 Studio with a CUDA-capable NVIDIA GPU. The locked environment
selects PyTorch 2.7.1/torchvision 0.22.1 with CUDA 12.6; these versions are listed
in the [official PyTorch matrix](https://pytorch.org/get-started/previous-versions/).
Linux CUDA training, smoke and evaluation are evidenced by the imported T4 run.
Run the smoke below again on a new machine before starting a new experiment.
No dependency changes or Lightning training framework are needed. Studio
[supports uv sync](https://studio.lightning.ai/docs/platform/build/ai-studio/modify-environment/)
and [persists its home directory](https://lightning.ai/docs/platform/build/ai-studio).

Upload this working tree (including `model/smoke.py`, `model/evaluate.py` and
`configs/qat.yaml`) or clone a revision containing it into
`$HOME/tinycnv-hardware-acceleration`. Do not copy a
Windows `.venv`. In the Studio Bash terminal, run:

```bash
cd $HOME/tinycnv-hardware-acceleration
uv python install 3.12
uv sync --locked --extra gpu
uv lock --check
export DATA=$HOME/cifar10
export RUN=$HOME/tinycnv-runs/seed42-v1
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
recipes with the measured seed-42 results above, not a guarantee of 78% on every
run. Use validation for recipe changes; reserve the official test set for final
reporting. Both recipes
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
Intermediate checkpoints and datasets remain excluded from Git. Selected final
references are retained under `artifacts/seed42-v1` as described above.

## FINN Dataflow Compilation

[finn/](finn/README.md) compiles the QONNX graph into a streaming accelerator with a
pinned FINN container and Vivado/Vitis 2026.2. `finn/package.sh` creates a
self-contained package for a machine that has these tools. FINN's converted graph is bit-identical to the integer
reference ([checks](results/finn/graph_checks.json)), and the
[folding table](results/finn/estimates/folding.csv) holds analytical estimates.
Two designs are routed, and their netlists return the golden logits
([results and limitations](finn/README.md#implemented-designs)).

## Timeloop Dataflow Exploration

The accelerator for the XCZU9EG comes from an automated [architecture exploration](docs/SWEEP_GUIDE.md); `rtl_v2/` implements its first candidate.
The first milestone used a fixed array:

[timeloop/](timeloop/README.md) models the proposed 8x8 W4A4 array (PE register
files, 16 KiB GLB, 18-bit accumulator buffer) in Timeloop v3.0.3 and compares
weight-stationary (WS) and output-stationary (OS) dataflows with identical bounded
mapper searches. Energy uses a relative energy table: it ranks dataflows on the
same hardware and is not an FPGA power estimate.

| Layer | WS cycles | OS cycles | WS energy/MAC | OS energy/MAC |
| --- | ---: | ---: | ---: | ---: |
| Conv1 | 18,432 | 6,912 | 3.88 | 3.36 |
| Conv2 | 18,432 | 18,432 | 1.78 | 1.77 |
| Conv3 | 18,432 | 18,432 | 2.23 | 2.12 |
| FC1 | 4,352 | 8,192 | 54.0 | 53.5 |
| FC2 | 45 | 128 | 60.0 | 59.1 |
| Network | 59,693 | 52,096 | | |

Conv2/Conv3 do not separate the dataflows: both reach the ideal 18,432 cycles,
and their 0–5% energy difference reverses when the register-file or accumulator
buffer energy is scaled by 0.25x or 4x. OS is recommended for the RTL: it takes
13% fewer cycles across the network (driven by Conv1) and 12% less on-chip energy.
The RTL should also let FC layers map M across the array columns; that variant
has not been evaluated. Full tables are in
[results/timeloop/summary.md](results/timeloop/summary.md). Assumptions the RTL
must confirm (buffer sizes, weight residency, Conv1 8-bit inputs, 32-bit logit
output) are listed in the [Timeloop README](timeloop/README.md#results).
