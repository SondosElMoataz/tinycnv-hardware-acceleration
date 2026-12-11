# Execution plan

Current workstream: Phase 1 model development. Implementation has not started.
Architecture and evaluation constraints are defined in
[requirements.md](requirements.md); agent workflow is defined in
[AGENTS.md](../AGENTS.md).

Status: `pending`, `in_progress`, `blocked`, `done`. Dependencies refer to task
IDs. A task is complete only when its acceptance criteria have been verified.

| ID | Task | Dependencies | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| SETUP-01 | Finalize repository setup | None | Python 3.12, locked CPU dependencies, imports, skill metadata, internal links and repository consistency checks pass; instructions and plan are shared by both agents. | done |
| P1-M01 | Define model and numerical contract | SETUP-01 | Configuration specifies the five compute layers, input scaling, biases, W4/A4 ranges and scale policy, rounding/clipping, accumulator and logit precision, tensor/flatten layouts and seed. Unresolved choices are explicit; APIs are checked against installed versions. | pending |
| P1-M02 | Implement FP32 TinyCNV reference | P1-M01 | Tests verify every layer shape, pooling, 1024-element flatten order and 10 logits for batch sizes 1 and 2; CPU forward/backward and evaluation behavior pass. | pending |
| P1-M03 | Implement Brevitas W4A4 model | P1-M02 | Tests verify signed W4 weights, unsigned A4 hidden activations, the unsigned 8-bit input contract, quantization boundaries and documented logit behavior; forward/backward checks pass without claiming native integer execution. | pending |
| P1-M04 | Verify export and integer equivalence | P1-M03 | An untrained smoke artifact exports to QONNX; reference and exported outputs agree under justified tolerances; per-layer integer vectors test rounding, saturation, overflow and BatchNorm folding. The selected FINN environment accepts the graph; unavailable tools leave this task blocked. | pending |
| P1-M05 | Establish training readiness | P1-M04 | CIFAR-10 transforms/splits, validation-only checkpoint selection, seed, optimizer/schedule and artifact identifiers are configured; a bounded CPU smoke test covers data loading, one training step and checkpoint reload. No full training or benchmark claim is required. | pending |

## Progress

- SETUP-01: Python 3.12.16; locked CPU sync, 18 dependency imports, CPU tensor
  operation, Ruff, both skill validators, internal links, TOML and directory
  checks passed. No tests exist yet. CUDA execution and FINN compatibility have
  not been verified. No implementation has been added.

Next implementation task: P1-M01. Full training, workload
analysis, GPU benchmarking and hardware implementation are outside this initial
workstream and must be planned when their prerequisites are available.
