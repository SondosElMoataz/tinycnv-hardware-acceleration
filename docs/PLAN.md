# Execution plan

Assigned workstream: Phase 1 model implementation, training and quantization.
Read [AGENTS.md](../AGENTS.md) and [requirements.md](requirements.md) before work.
Status: `pending`, `in_progress`, `blocked`, `done`. Resume the first incomplete
task with completed dependencies; verify acceptance before marking it done.

## Tasks

| ID | Task | Dependencies | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| SETUP-01 | Repository and CPU environment | None | Locked Python 3.12 setup, imports, instructions, skills and internal links verified. | done |
| P1-M01 | Model and numerical contract | SETUP-01 | Versioned configuration defines five layers, shapes/layouts, preprocessing, biases, BatchNorm, quantizer ranges/scales/rounding, accumulator/logit conventions and seed. Tests check course constraints and installed Brevitas behavior; export choices remain explicit. | done |
| P1-M02 | FP32 reference | P1-M01 | Tests cover layer shapes, pooling, flatten order, 10 logits, batches 1/2, CPU forward/backward and evaluation behavior. | done |
| P1-M03 | CIFAR-10 data pipeline | P1-M02 | Seeded train/validation split is disjoint; augmentation is training-only and preprocessing matches the contract. Local-fixture tests pass; real-data loading is checked when available. Test data is never used for tuning. | done |
| P1-M04 | Brevitas W4A4 model | P1-M02 | Tests cover signed W4 weights, unsigned A4 activations, the 8-bit RGB boundary, quantization limits, gradient flow and checkpoint reload. Training tensors are distinguished from deployment integers. | done |
| P1-M05 | Training and evaluation engine | P1-M03, P1-M04 | Seed, optimizer and schedule are configurable; synthetic smoke tests cover training, validation-only best-checkpoint selection and resume including optimizer/scheduler/RNG state. Evaluation uses inference mode and sample-weighted accuracy/loss. | done |
| P1-M06 | FP32 baseline training | P1-M05 | A reproducible run records split, configuration, versions, command, curves and validation-selected checkpoint. Verify dataset/compute prerequisites before the full run. | pending |
| P1-M07 | W4A4 QAT and final evaluation | P1-M06 | Fine-tune the selected FP32 model; select by validation; evaluate all 10,000 test images. Report actual accuracy against the 78% minimum, including unsuccessful runs. Reload reproduces evaluation. | pending |
| P1-M08 | Model artifact handoff | P1-M07 | Retain final checkpoints, hashes, configuration, preprocessing, quantizer metadata, labels and reproduction commands. Consumers can reload the reference; unassigned exports are not claimed complete. | pending |

## Shared interfaces and scope

- This workstream supplies the trained PyTorch/Brevitas reference, checkpoint
  identity, preprocessing, tensor layouts, numerical conventions and accuracy.
- QONNX export/cleanup, integer `.hex`/`.mem` weights, per-layer golden vectors
  and BatchNorm folding have no assigned owner. Packing, scale/bias encoding,
  rounding equivalence and integer-logit conversion require agreement with
  consumers before implementation. Export is not a dependency of model training.
- Workload analysis, Roofline/Amdahl modeling, GPU benchmarking, Timeloop, RTL
  and FINN compilation are separate workstreams. CUDA may be used for training;
  do not add hardware performance or power measurements.

## Progress

- SETUP-01: locked CPU setup, 18 imports, CPU tensor operation, Ruff, skills and
  documentation checks passed. CUDA training is not yet verified.
- P1-M01: [model configuration](../configs/model.yaml) and
  [six contract tests](../tests/test_model_contract.py) verified against Brevitas
  0.13.4. All tests, Ruff/format, lockfile, links and task dependencies pass;
  independent review found no actionable issues. PyTorch emits an upstream
  named-tensor warning. Training and deployment/export equivalence are untested.
- P1-M02: [FP32 reference](../model/tinycnv.py) and six behavioral tests pass,
  including a CPU optimizer step and evaluation-mode BatchNorm checks. Training
  batches require at least two samples because FC1 uses BatchNorm1d.
- P1-M03: [data pipeline](../model/data.py) passes five local-fixture tests for
  disjoint stratified splits, seed reproducibility, RGB scaling, training-only
  augmentation and invalid split sizes. Defaults reserve 5,000 training images
  for validation; the official test set stays separate. Real-data loading passed
  in the CPU smoke recorded under P1-M05. Loader/shuffle/worker RNG
  state remains part of P1-M05 training-engine work.

- P1-M04: [W4A4 model](../model/quantized.py) passes four tests covering all
  pixel codes, quantizer ranges, CPU gradients and exact state reload. FP32
  weights/BatchNorm transfer exactly; disabled-quantizer output matches FP32.
  Enabled quantizers intentionally change outputs; no deployment equivalence
  or native integer execution is claimed.

- P1-M05: [training engine](../model/train.py) and nine synthetic-data tests
  verify sample-weighted inference metrics, validation-only checkpoint selection,
  configurable optimizers/schedules, exact CPU epoch-boundary resume for FP32
  and QAT, worker RNG replay and CLI warm-start from FP32. Brevitas state must
  load before constructing the optimizer because loading recreates quantizer
  parameters. The full suite passes: 30 tests, one upstream named-tensor warning.
  Real CIFAR-10 CPU smoke passed on 2026-12-11 using the existing
  `model.smoke` runner: one epoch per model, 32 training/16 validation images,
  batch size 8, seed 42 and two CPU threads. Both models updated weights and
  reloaded `best.pt`/`last.pt` with exact logits and validation metrics. FP32
  weights/BatchNorm transferred exactly to W4A4; disabling quantizers reproduced
  FP32 logits exactly. Results, versions, split indices and checkpoint hashes:
  `checkpoints/cifar10-cpu-smoke-20261211/summary.json` (local, ignored).
  Reproduce with `uv run --locked --extra cpu python -m model.smoke --data-root data --output checkpoints/cifar10-cpu-smoke-repeat --download`
  using a new output directory. Full training and GPU training/replay remain
  unverified; P1-M06/P1-M07 remain pending.

- P1-M06/P1-M07 execution preparation: [README](../README.md#lightning-ai-studio-p1-m06-and-p1-m07)
  records Studio setup, dataset preparation, bounded CUDA smoke, FP32/QAT runs,
  resume, final evaluation and persistent artifact download. FP32 retains the
  100-epoch recipe; [QAT](../configs/qat.yaml) starts with 30 epochs and LR 0.001.
  Neither recipe has measured final accuracy. The existing smoke runner now
  accepts a device; its updated real-CIFAR-10 CPU run passed both models at
  `checkpoints/studio-prep-cpu-smoke/summary.json` (local, ignored).
  [Evaluation](../model/evaluate.py) uses saved configurations and all test
  samples, checks metrics after a second reload, and records checkpoint hash,
  versions and the 78% comparison. Two fixture tests cover FP32/W4A4 and partial
  batches. Verification: 32 tests pass, one upstream warning; Ruff, formatting,
  lockfile and diff checks pass. Locked Linux x86-64 GPU dependency selection
  passes `uv sync --locked --extra gpu --python-platform x86_64-unknown-linux-gnu --dry-run`.
  Linux/CUDA runtime and GPU resume remain unverified on the local Windows CPU
  environment. No full training or final real-test-set evaluation was launched.

Next: run the documented CUDA preflight and smoke in Studio before P1-M06.
P1-M06/P1-M07 remain pending until their training/evaluation acceptance criteria
are met; preparation does not establish accuracy or GPU reproducibility.
