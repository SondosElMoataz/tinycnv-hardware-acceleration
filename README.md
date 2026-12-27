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

### Experiments

Each experiment is one folder: `experiments/NN-name/`. 
To Run it start from the repository root.

| Shared by all experiments | What |
| --- | --- |
| `configs/zu9eg.yaml` | FPGA limits ([chip specs](docs/zu9eg/README.md)) |
| `timeloop/prob/` | Layer shapes |
| `timeloop/constraints/` | `hardware.yaml` (always used) and dataflows: `os`, `ws`, `rs` |
| `experiments/run_timeloop_expr.py` | Runs Timeloop, writes `results.csv` |

**1. Create** from the closest experiment

**2. Timeloop files** in `timeloop/`
- `arch_*.yaml`: PEs, memories, bandwidth
- `ert_*.yaml`: energy per access, update it with the architecture
- extra constraints, such as tiling
- `config.yaml`: the `axes` to combine; every combination is searched

**3. Run Timeloop**

```bash
export PATH=~/tools/timeloop/build:$PATH LD_LIBRARY_PATH=~/tools/timeloop/build:$LD_LIBRARY_PATH
uv run --locked --extra cpu python experiments/run_timeloop_expr.py $E/config.yaml               # all
uv run --locked --extra cpu python experiments/run_timeloop_expr.py $E/config.yaml layer=conv2   # one layer
```

**4. Plot** (edit `plot.py` for your axes)

```bash
uv run --locked --extra cpu python $E/plot.py
```

**5. RTL**: copy the baseline, then edit `$E/rtl/`

**6. Simulate** (Icarus Verilog and Verilator)

```bash
uv run --locked --extra cpu python -m rtl.tb.folded_vectors --data-root data   # test vectors, once
bash $E/rtl/tb/run.sh
```

**7. Vivado**: timing, resources and power, at 10 ns without zero gating

```bash
vivado -mode batch -source $E/rtl/vivado/implement.tcl -tclargs build/vivado/03-my-idea 10 0
```

Power from this step is a rough estimate. For power from simulated activity, see the [RTL README](rtl/README.md#implementation-and-benchmark).

**8. Write the result** in `$E/README.md`


## Designs, results and reproduction

| Design | Implementation | Results | Run |
| --- | --- | --- | --- |
| Baseline 8x8 RTL, zero gating | [`rtl/`](rtl/README.md) | [results/rtl](results/rtl) | [rtl/README.md](rtl/README.md#reproduce-verification) |
| RTL V2, layer-reused array | [`rtl_v2/`](rtl_v2/README.md) | [experiment 11](experiments/11-rtl-v2/README.md) | `bash experiments/11-rtl-v2/run.sh` |
| RTL V2 with AXI DMA | `rtl_v2/axi/` at `dca2e67`\* | [experiment 11](experiments/11-rtl-v2/README.md#memory-interface) | `rtl_v2/axi/README.md`\* |
| DSP packing ablation | `experiments/synthesis/` at `f9104b3`\* | [experiment 11](experiments/11-rtl-v2/README.md#dsp-packing-ablation) | `experiments/synthesis/README.md`\* |
| Layer pipeline | [`experiments/12-pipeline-rtl/`](experiments/12-pipeline-rtl/README.md) | same directory | same README |
| Pipeline memory interface | [`experiments/14-memory-interface/`](experiments/14-memory-interface/README.md) | same directory | same README |
| FINN, two verified designs | [`finn/`](finn/README.md) at `12b0634`\* | [results/finn](results/finn) | [finn/README.md](finn/README.md) |
| GPU | [`gpu/`](gpu) | [results/gpu](results/gpu) | `python -m gpu.benchmark` |
| Comparison | `analysis/benchmark_table.py` | [results/comparison.md](results/comparison.md) | `python -m analysis.benchmark_table` |
| Demo, both custom designs | [`demo/`](demo) | - | `python -m demo.run_pipeline`, `python -m demo.run_reuse` |
| Paper | [`docs/paper/`](docs/paper) | [ieeeconf.pdf](docs/paper/ieeeconf.pdf) | [Evidence of every table](docs/paper/tables/evidence.md) |

\* On the branch `rtl-v2-accelerator`, which also holds the automated tests: `git worktree add ../tinycnv-rtl-v2 origin/rtl-v2-accelerator`.
Vivado runs need Vivado 2026.2 and a licence for the XCZU9EG.

## Known limitations

- **Pipeline (12):** the routed netlist gives six false output pulses after reset. Not fixed. Its power is provisional, because the activity conversion can assign toggles to the wrong bits of a bus.
- **Pipeline memory interface (14):** simulated with a stand-in for the pipeline; not verified with the pipeline itself, not routed.
- **RTL V2 memory interface:** the external memory is a simulation model. No design ran on a board or with physical DDR.
- **Power:** FPGA figures are Vivado estimates of the chip from simulated activity; GPU figures are measured for the whole board.
- **GPU:** busy time was recorded, not SM occupancy. W4A4 is simulated in floating point.
- **Fmax** is estimated from slack; results use the clock at which each design was routed.
- **Exploration:** 43 of 64 Timeloop runs finished; the five shortlisted designs are complete.
- **FINN:** the throughput design was placed and routed outside the container; the flow has no uninterrupted container run. The `e12_max` figures of experiment 13 have no retained reports.

## Repository Structure

| Directory | Description |
|---|---|
| `model/` | Model implementation, training and quantization |
| `analysis/` | Workload, Roofline and Amdahl's Law analysis |
| `gpu/` | GPU benchmarking and profiling |
| `artifacts/` | Model checkpoints and exported artifacts |
| `configs/` | Experiment configurations |
| `timeloop/` | Architectural modeling and dataflow exploration |
| [`rtl/`](rtl/README.md) | SystemVerilog accelerator, host interface and checkpoint-based simulation |
| `finn/` | FINN compilation and folding configurations |
| `results/` | Experimental results and figures |
| `docs/` | Technical documentation |
| [`docs/paper/`](docs/paper) | Research paper |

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

## Timeloop Dataflow Exploration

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

