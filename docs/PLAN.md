# Execution plan

Assigned workstreams: model implementation, FP32 training and Brevitas W4A4
QAT, Timeloop/Accelergy dataflow exploration, custom RTL simulation, the
integer/QONNX exports (H01–H04) and FINN compilation.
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
| P1-M06 | FP32 baseline training | P1-M05 | A reproducible run records split, configuration, versions, command, curves and validation-selected checkpoint. Verify dataset/compute prerequisites before the full run. | done |
| P1-M07 | W4A4 QAT and final evaluation | P1-M06 | Fine-tune the selected FP32 model; select by validation; evaluate all 10,000 test images. Report actual accuracy against the 78% minimum, including unsuccessful runs. Reload reproduces evaluation. | done |
| P1-M08 | Model artifact handoff | P1-M07 | Retain final checkpoints, hashes, configuration, preprocessing, quantizer metadata, labels and reproduction commands. Consumers can reload the reference; unassigned exports are not claimed complete. | done |

## Shared interfaces and scope

- This workstream supplies the trained PyTorch/Brevitas reference, checkpoint
  identity, preprocessing, tensor layouts, numerical conventions and accuracy.
- Agreed team responsibilities: BatchNorm folding, the integer-only reference,
  `.hex`/`.mem` export and golden vectors (H01–H03) belong to the
  workload/export member, who also owns the RTL Global Buffer and testbenches.
  QONNX export (H04, Week 14) belongs to the GPU/Timeloop member. H01–H04
  were reassigned to and implemented in this workstream.
- Workload analysis, Roofline/Amdahl modeling and GPU benchmarking are separate
  workstreams; Timeloop exploration and FINN compilation are tracked below. CUDA may be used for training;
  do not add hardware performance or power measurements.

## Model-to-hardware handoff

The integer reference, hardware vectors and QONNX graph are exported from the
retained W4A4 checkpoint. Formats are in [hw/README.md](../artifacts/seed42-v1/hw/README.md).

| ID | Task | Dependencies | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| H01 | Integer arithmetic contract and BatchNorm folding | P1-M08 | Preserve W4 codes/checkpoint; fold four inference BatchNorms into signed per-channel affine coefficients and integer activation thresholds. Specify rounding, saturation, negative/zero slopes and accumulator bounds; test ties and compare real-checkpoint stages on CPU, recording disagreements rather than assuming equivalence. | done |
| H02 | Integer-only TinyCNV reference | H01 | Integer RGB, padding, five integer MAC layers, threshold/ReLU, pooling and CHW flatten; signed 32-bit logits with explicit scale and overflow checks. Layer traces and held-out evaluation compare integer codes/logits/predictions to Brevitas, report every discrepancy and actual accuracy. No retraining. | done |
| H03 | Integer weights, thresholds and golden vectors | H02; RTL interface agreement | Export signed W4 `.hex`/`.mem`, thresholds/bias, scales, labels and layer vectors for fixed real CIFAR-10 indices; define packing/order/endianness, shape, dtype and boundaries. Round-trip decode and exact integer-reference comparison; include checkpoint/file hashes and commands. | done |
| H04 | QONNX export and cleanup | H01; FINN consumer interface agreement | Export the same checkpoint using installed supported Brevitas/QONNX APIs; preserve quantization/layouts, validate graph and sample outputs before/after cleanup. Record versions, hashes and differences from H02; no FINN build. | done |

Cross-workstream interfaces to agree before H03/H04: OIHW/OI weight order, NCHW
activation order and CHW flatten; nibble placement, word size and endianness;
threshold direction/tie comparison, coefficient/storage widths and overflow;
FC2 integer-logit scale; pre/post-activation and pre/post-pool vector boundaries;
QONNX tensor layouts, quantization operators and FINN-supported graph transforms.
H01 defines a CPU reference representation, not a finalized bus or memory format.
Original `configs/model.yaml`, trained checkpoints and imported evidence remain
unchanged. Integer behavior and accuracy require H02 validation, not inference
from the fake-quantized training representation.

External dependencies only (no implementation assigned here): workload analysis
and CUDA benchmarking can consume P1-M08 now; Roofline/Amdahl need workload and
GPU measurements; shared-vector RTL sign-off needs H02/H03 and TL-05. Week 12 still
requires the other teams' analysis, GPU results and all-layer RTL verification. Training logs
and accuracy reports are not GPU latency, throughput or power benchmarks.

## Timeloop dataflow exploration

Course Step 2.1: model the proposed PE array, register files and global buffer in
Timeloop, and compare at least two dataflows on Conv2/Conv3 to justify the RTL
dataflow and tiling. Implementation: [timeloop/](../timeloop/README.md); results:
[results/timeloop](../results/timeloop/summary.md). Timeloop v3.0.3 with a relative ERT.

| ID | Task | Dependencies | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| TL-01 | Environment and workload | Course specification | Existing v3 install runs a reference smoke test; layer files match spec shapes, MACs and tensor sizes in both the checker and Timeloop outputs. | done |
| TL-02 | Hardware and energy model | TL-01 | 8x8 array, PE RFs, GLB, AccBuf and MainMemory with W4/A4/18-bit widths; physical rules separate from dataflows; v3 syntax; documented relative ERT checked for dataflow bias. | done |
| TL-03 | WS vs OS on Conv2/Conv3 | TL-02 | Identical bounded searches; cycles, utilization, energy breakdown, accesses and tiling reported; WS/OS ranking tested against coefficient scaling. | done |
| TL-04 | Unconstrained reference and other layers | TL-03 | Free search on Conv2/Conv3; WS/OS utilization and cycles on Conv1/FC1/FC2. | done |
| TL-05 | RTL dataflow recommendation | TL-04 | Selected dataflow and per-layer mappings retained in `timeloop/mappings/`, reproducible with `timeloop-model`; open hardware assumptions listed for RTL. | done |
| TL-06 | OS architecture sweep | TL-05 | Baseline results untouched; array size, port width, GLB capacity and weight residency compared with the 8-bit Conv1 and two-axis FC forms; every run passes `check_workload.py`; findings in `timeloop/README.md`. | done |
| TL-07 | FPGA-derived architecture exploration | TL-06 | Stages S1-S5 of the [Milestone 2 plan](MILESTONE_2_PLAN.md) meet their acceptance criteria. All 133 runs finished; OS supported as the base dataflow; `os32x8l9crs` is the reference design. | done |
| TL-08 | Unified chip-aware exploration | TL-07 | [`explore.py`](SWEEP_GUIDE.md) screens, ranks and shortlists from `explore.toml`; every dataflow gets the same options and a design in Timeloop; its 64 Timeloop runs finish; the report compares free mappings with ours and gives layer results. 43 runs finished; the other 21 check three extra designs, do not affect the choice and are optional. | in_progress |
| TL-09 | Synthesis of the shortlist | TL-08 | The 14 [Vivado runs](../experiments/synthesis/README.md) finish; measured LUTs and clocks replace the assumptions in `explore.toml`; the weight-stationary candidate is measured with its own module or excluded with a reason; one architecture is selected. 16x8x36 is implemented (RTL-06); no other run is retained. Next: `S_32x8x27_fixed` and `S_16x8x36_fixed`. | in_progress |
| TL-10 | Shared design for the open-search mappings | TL-08 | 32x8x27, 48x8x12 and 16x8x36 each run all five layers on one parameterized array; every partial sum matches the exported golden sums; schedules and cost compared with the fixed mappings in [`shared_design.md`](../results/timeloop/open/shared_design.md); portable Vivado 2026.2 package. Vivado not run. | done |

## FINN compilation

Course Phase 3. Criteria, evidence, audit and risks are in the [FINN plan](FINN_PLAN.md);
setup and commands in [finn/README.md](../finn/README.md). Independent of the Timeloop
and RTL tasks, except that the comparison needs both designs in the same Vivado version.

| ID | Task | Dependencies | Status |
| --- | --- | --- | --- |
| F01 | Execution environment: portable package, Docker, FINN v1.0.0-alpha, licensed Vivado and Vitis 2026.2 | Target machine | in_progress |
| F02 | Graph conversion with bit-exact checks | H02–H04, F01 | done |
| F03 | PE/SIMD folding exploration | F02 | in_progress |
| F04 | Hardware generation, C++ and RTL simulation | F01, F03 | done |
| F05 | Post-route implementation | F04 | done |
| F06 | SAIF power | F05 | done |
| F07 | Results and paper input | F04–F06 | in_progress |

## Specification audit

Against the [course specification](../CMP627_DNN_Hardware_Acceleration_Project.pdf), 2026-12-26.

| Requirement | State | Evidence or gap |
| --- | --- | --- |
| **Week 12** | | |
| Checkpoint with at least 78% accuracy | Met | 81.53% on 10,000 images |
| One checkpoint for all targets; BatchNorm folded; three exports | Met | H01-H04 |
| Workload, Roofline and Amdahl analysis | Met | [Milestone report](first-milestone/first_milestone_report.pdf) |
| GPU benchmark at batch 1 and 64 with power | Met | [results/gpu](../results/gpu); W4A4 on the GPU is a simulation |
| Timeloop comparison of two or more dataflows on Conv2/Conv3 | Met | TL-03, TL-07 |
| RTL verified against golden tensors on all layers | Met | RTL-01, RTL-03, RTL-05 |
| **Week 14** | | |
| Specialization with an ablation | Met by the baseline with zero gating (Track A) | RTL-02, RTL-04: routed with gating off and on; gating raised power by 2% |
| The same for RTL V2: DSP packing (Track C) | Met on one block | [Routed with packing on and off](../experiments/11-rtl-v2/README.md#dsp-packing-ablation): 36 against 144 DSPs for 144 multipliers, 824 against 768 LUTs, 0.083 against 0.173 W dynamic, both meeting 4 ns. A complete array without packing does not fit the chip. Implementation: `f9104b3` on `rtl-v2-accelerator` |
| Custom RTL routed, WNS >= 0, SAIF power | Met | RTL-04, RTL-06 |
| Memory interface of the custom RTL and effect of data movement | Met in simulation and routing | RTL-08: [results](../experiments/11-rtl-v2/README.md#interface-results); external memory is a model, no board run |
| FINN build with tuned folding | Met | F04: `v2_resources`, `v2_throughput_optimized` ([results](../finn/README.md#implemented-designs)) |
| FINN verified with C++ or RTL simulation | Met | F04: C++ and stitched-IP RTL simulation; the routed netlists also return the golden logits |
| FINN routed on the same part with SAIF power | Met | F05, F06 |
| Three-way comparison table | Met | [comparison.md](../results/comparison.md), with the formulas of the specification |
| GPU SM utilization | Partly met | NVML busy time is reported; SM occupancy was not measured |
| IEEE paper, 6-8 pages | Met | [8 pages](paper/ieeeconf.pdf), ICCV style of IEEE/CVF |
| Live demo | **Open** | No script or plan |
| Reproducible repository | Met except FINN | [Commands](../README.md#reproduce-from-a-fresh-clone); the current FINN scripts have no uninterrupted run in the container yet |

Milestone report and current table use different boundaries: the report gives the baseline 0.810 ms and 0.585 mJ from start to done with the image loaded, and GPU energy over the whole
measurement window (17.81 mJ). The paper should use [comparison.md](../results/comparison.md).

The FINN partners of RTL V2 are [measured](../finn/README.md#implemented-designs): one stays within its LUTs, BRAM and DSPs, the other has 1.24 times its throughput. To settle for the
paper: whether RTL V2 or the baseline fills the RTL column.

## Deferred engineering

Scheduled after Milestone 1 (Week 12). This work is non-blocking: no
milestone, handoff or other workstream depends on it. Completed tasks and
historical artifacts under `seed42-v1` stay unchanged. When implemented, extend
the existing checkpoint, `history.json` and evaluation-report metadata in
`model/train.py` and `model/evaluate.py`. Do not add a tracking service or a
separate metadata framework.

| ID | Task | Dependencies | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| ENG-01 | Experiment tracking, artifact provenance and reproducibility | Milestone 1 | Each training and evaluation run records: an automatic run ID; the SHA-256 of any `--fp32-checkpoint`/`--resume` parent, hashed from the bytes before loading; CLI arguments; hashes of the resolved configurations; the Git commit and dirty state; a dataset split identity (seed, sizes and a split-index hash); and environment metadata (Python, packages, device, CUDA). Training refuses to overwrite a non-empty output directory unless explicitly requested. Resume rejects a mismatched configuration, split or parent. Runs write a checksum manifest of their outputs, and evaluation verifies the checkpoint against the expected hash. Tests cover the metadata, overwrite refusal, resume mismatches and integrity failures without training on real data. | pending |

## Progress

- SETUP-01: locked CPU setup, 18 imports, CPU tensor operation, Ruff, skills and
  documentation checks passed. CUDA training is evidenced by the imported T4 run.
- P1-M01: [model configuration](../configs/model.yaml) and
  six contract tests (`tests/test_model_contract.py` on `rtl-v2-accelerator`) verified against Brevitas
  0.13.4. All tests, Ruff/format, lockfile, links and task dependencies pass;
  independent review found no actionable issues. PyTorch emits an upstream
  named-tensor warning. Deployment/export equivalence remains untested.
- P1-M02: [FP32 reference](../model/tinycnv.py) and six behavioral tests pass,
  including a CPU optimizer step and evaluation-mode BatchNorm checks. Training
  batches require at least two samples because FC1 uses BatchNorm1d.
- P1-M03: [data pipeline](../model/data.py) passes five local-fixture tests for
  disjoint stratified splits, seed reproducibility, RGB scaling, training-only
  augmentation and invalid split sizes. Defaults reserve 5,000 training images
  for validation; the official test set stays separate. Real-data loading passed
  in the CPU smoke recorded under P1-M05. Full-run split indices were reproduced
  locally against the imported checkpoints; train and validation are disjoint.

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
  using a new output directory. Full CUDA training is evidenced below; GPU
  resume replay remains unverified.

- P1-M06/P1-M07 execution preparation: [README](../README.md#lightning-ai-studio-p1-m06-and-p1-m07)
  records Studio setup, dataset preparation, bounded CUDA smoke, FP32/QAT runs,
  resume, final evaluation and persistent artifact download. FP32 retains the
  100-epoch recipe; [QAT](../configs/qat.yaml) starts with 30 epochs and LR 0.001.
  The existing smoke runner now
  accepts a device; its updated real-CIFAR-10 CPU run passed both models at
  `checkpoints/studio-prep-cpu-smoke/summary.json` (local, ignored).
  [Evaluation](../model/evaluate.py) uses saved configurations and all test
  samples, checks metrics after a second reload, and records checkpoint hash,
  versions and the 78% comparison. Two fixture tests cover FP32/W4A4 and partial
  batches. Verification: 32 tests pass, one upstream warning; Ruff, formatting,
  lockfile and diff checks pass. Locked Linux x86-64 GPU dependency selection
  passes `uv sync --locked --extra gpu --python-platform x86_64-unknown-linux-gnu --dry-run`.
  CUDA runtime is subsequently evidenced by the imported experiment; GPU resume
  replay remains unverified.

- P1-M06: imported the completed Lightning Studio `seed42-v1` experiment from
  source revision `64deef6cbcbb6f4e61283e4f460a9df6a8894a5b`. Tesla T4,
  Python 3.12.13, PyTorch 2.7.1+cu126, Brevitas 0.13.4; 100 FP32 epochs,
  seed 42, batch 64. Maximum validation accuracy is 84.50% at epoch 89.
  [Original test evaluation](../results/seed42-v1/originals/fp32/test.json):
  83.74%, loss 0.477862, all 10,000 official test images, exact CUDA metric
  reload. [Learning curves](../results/seed42-v1/fp32-learning-curves.png)
  are generated directly from the complete archived history.
- P1-M07: 30 QAT epochs, LR 0.001 and cosine decay. Selected epoch 30 has
  validation accuracy 82.08%. [Original test evaluation](../results/seed42-v1/originals/w4a4/test.json):
  81.53%, loss 0.552069, all 10,000 images; exceeds the 78% minimum by 3.53
  percentage points and trails FP32 by 2.21 points. CUDA evaluation records
  exact reload. [Learning curves](../results/seed42-v1/w4a4-learning-curves.png)
  retain all epoch measurements. CUDA smoke verifies FP32 transfer.
  Initialization provenance: the QAT checkpoint stores no source path or hash
  (`model/train.py` saves none). The recovered Studio shell-history excerpt
  [training-commands.txt](../results/seed42-v1/originals/training-commands.txt)
  (five entries from 24–36, recovered 2026-12-12, listed in `originals.sha256`) shows QAT
  was started in entry 28 with `--fp32-checkpoint "$RUN/fp32/best.pt"`. Entry 36
  generated the checksum manifest after evaluation. The excerpt omits the other
  history entries, so it cannot rule out commands between them. The original
  checksum manifest, [checkpoints.sha256](../results/seed42-v1/originals/checkpoints.sha256),
  lists `fp32/best.pt` as `1af3f822…5903`. The recovered copy of that manifest
  is identical to the archived one, and all four listed best/last checkpoints
  in the local archive, plus both tracked selected checkpoints
  ([SHA256SUMS](../artifacts/seed42-v1/SHA256SUMS)), match it.
  This manifest was written after training finished (archive time 20:18), not
  at QAT start, so it is not a contemporaneous pre-QAT checksum. Linking it to
  the file QAT read relies on `$RUN/fp32/best.pt` not changing in between.
  Two facts support that: QAT writes only under `$RUN/w4a4`, and the file's
  archive modification time (19:09) is before FP32 `last.pt` (19:12) and
  the QAT outputs (19:33). Weight comparison on CPU is consistent with this:
  QAT weights are 6.5–16% (relative L2, per layer) from FP32 `best.pt`,
  against 210–430% from the smoke FP32 checkpoint. On its own, it cannot
  separate `best.pt` from `last.pt`, which differ by 0.3–2.2%. The recorded
  command and checksum identify the FP32 initialization checkpoint as
  `1af3f822…5903`; no retraining was performed.
- P1-M08: retained both selected [final references](../artifacts/seed42-v1),
  checkpoint hashes, consumer metadata, label order, architecture/preprocessing,
  numerical contract, training/data configurations, versions and reproduction
  instructions in README. All eight archived best/last/smoke checkpoint hashes
  match their recorded manifests; selected hashes also match GPU test reports.
  History/checkpoint configurations, selection epochs and split indices agree.
  Original reports/logs/configurations remain byte-preserved under
  [originals](../results/seed42-v1/originals), with a separate hash manifest.
  The original archive remains local and ignored, retaining last/smoke weights;
  only final selected checkpoints are tracked. Source files and lockfile match
  the recorded Git revision after newline normalization, but the bundle lacks
  a dirty-tree patch, source snapshot and exact invocation log. Reproduction
  commands are documented, not represented as recovered execution evidence.
  Both final checkpoints load strictly and reproduce CPU logits exactly.
  Independent local CPU test evaluations reproduce metrics on reload: FP32
  83.74%, W4A4 81.57% (four more correct images than CUDA). Original CUDA
  measurements remain authoritative for this experiment; exact cross-device
  equivalence and GPU resume replay are not claimed. Export work remains open.
  Import verification: 32 tests pass with one upstream named-tensor warning;
  Ruff, plotting-script formatting, lockfile and diff checks pass. Learning
  curves were visually checked; no GPU runtime was available locally.

Reference artifacts and their loading/evaluation handoff (P1-M08) are complete.
FP32 results, QAT evaluation and QAT initialization provenance are verified.
Integer/QONNX exports and golden vectors are complete (H02–H04). FINN's conversion
steps accept the QONNX graph (F02), and two designs are implemented from it (F04-F06).

- H01: [folding compiler and audit](../model/folding.py) and the
  [arithmetic contract](requirements.md#batchnorm-folding-reference-h01) preserve
  the trained W4 codes and freeze the four BatchNorms into signed affine terms
  and integer activation thresholds. Binary-rational threshold compilation
  handles nearest-even ties, zero/negative slopes and saturation without
  re-quantizing weights. [CPU audit](../results/seed42-v1/bn-folding.json) of the
  retained checkpoint on 16 fixed CIFAR-10 validation images covers 459,776
  activation codes with zero mismatches; maximum pre-activation error is
  2.3914e-6. Each stage receives original Brevitas inputs, so full-network
  integer equivalence and accuracy remain H02, not a completed claim.
  Four new tests cover rational rounding, signed/constant folds, invalid inputs,
  bounds and unchanged checkpoint state. Verification: 36 tests pass with one
  upstream warning; Ruff, format, lockfile and diff checks pass. Both final
  checkpoint hashes and original `configs/model.yaml` are unchanged.

- Handoff check (2026-12-12): `SHA256SUMS` verifies both final checkpoints and
  metadata. The H01 audit reproduced on CPU matches the retained
  `bn-folding.json` exactly, apart from the recorded torch version. 36 tests
  pass; Ruff, format and lockfile checks pass.

- H02: [integer model](../model/integer_reference.py) runs all 10,000 CIFAR-10
  test images with integer MACs, thresholds, pooling and integer FC2 logits
  (`logit_scale` 0.042779). [Report](../results/seed42-v1/integer-test.json):
  integer accuracy 81.62%; Brevitas in the same run 81.54% (81.57% in the
  batch-64 report). 22 predictions differ. Code mismatches along each model's
  own path: conv1 225, conv2 467, conv3 770, fc1 327 (rounding near ties,
  then propagated). Largest sums stay below the folding bounds; FC2 peak 504.
- H03: [export](../model/export_hw.py) writes `.hex`/`.mem` weights, thresholds,
  pixels and per-layer vectors for test images 0–15 to
  [artifacts/seed42-v1/hw](../artifacts/seed42-v1/hw/README.md), with labels,
  logits, scales and SHA-256 in `manifest.json`. `weights.hex` and
  `thresholds.hex` are byte-identical to the RTL fixtures.
- H04: [export](../model/export_qonnx.py) writes raw and cleaned QONNX graphs
  (Brevitas 0.13.4, QONNX 1.0.0, onnxoptimizer added) to
  [artifacts/seed42-v1/qonnx](../artifacts/seed42-v1/qonnx).
  [Report](../results/seed42-v1/qonnx-export.json): both match Brevitas on 100
  test images (same predictions, max logit difference 1.9e-6).

The model workstream (SETUP-01, P1-M01–P1-M08, H01–H04) is complete. ENG-01 is
deferred and non-blocking.

- TL-01: the existing Timeloop v3.0.3 install needed only `LD_LIBRARY_PATH` set to
  its build directory (the binaries have no RPATH); no rebuild. Reference smoke runs
  reproduced the stored assignment and Eyeriss-like results exactly.
  `check_workload.py` matches all five layer files and the 12 retained runs to the
  course shapes (2,867,840 MACs).
- TL-02: physical parameters, hardware rules and dataflows are in separate files.
  Two biases were found in the energy model and corrected. v3 prices
  spatial-reduction adders at 0 and gives each network a single word width:
  `summarize.py` recosts array traffic per data space with 18-bit partial sums,
  and adds no adder energy because both dataflows perform one add per MAC. A
  flat RF cost overcharged OS by about 5x on PsumRF accesses; the ERT now
  scales storage energy by sqrt(capacity). The superseded runs are not retained.
- TL-03/TL-04: four threads, one run at a time, 10,000 valid mappings per search
  (v3 divides this to 2,500 per thread) or 1,000 non-improving. Conv2/Conv3: WS
  and OS both take 18,432 cycles at 1.00 utilization; energy differs by 0–5%,
  and the ranking reverses under 0.25x/4x scaling of the RF or AccBuf
  coefficients. Conv1: OS 6,912 vs WS 18,432 cycles. FC1: WS 4,352 vs OS 8,192
  cycles; both are bound by GLB weight bandwidth (4,096-cycle floor). Network:
  OS 52,096 vs WS 59,693 cycles, with 12% less on-chip energy. The bounded free
  search did not converge (worse EDP than WS/OS), so it is reported as an energy
  reference only.
- TL-05: recommend OS for the RTL, with FC layers allowed to use M on both array
  axes. All 10 retained mappings reproduce their search results exactly under
  `timeloop-model`. Open items (see `timeloop/README.md`): buffer sizes, on-chip
  weight residency, Conv1 8-bit input width. The OS mapping for FC with M on
  columns has not been run. The relative ERT ranks dataflows; it does not predict
  FPGA power.
- Integration check (2026-12-12): transferred files match the standalone source.
  `check_workload.py` passes all layers and runs; `summarize.py` regenerates
  `summary.csv`/`summary.md` byte-identically; all 10 retained mappings equal the
  search outputs. Shapes match `configs/model.yaml`. The H01 bounds (maximum
  107,520, FC1) fit the 18-bit signed accumulator; the earlier README figures
  assumed |W| <= 8, and the per-thread search size was misstated. Neither
  changes a result.
- RTL dependencies: 18-bit accumulators are valid only while folded BatchNorm
  remains a threshold comparison on the raw sum; 32-bit FC2 logits need sign
  extension; Conv1 needs an 8b x 4b multiply; pooling/thresholding/flatten and
  the FC OS variant are unmodelled; GLB, AccBuf and RF sizes and MainMemory
  placement remain provisional.
- TL-06 (2026-12-13): 48 searches with `mapper_explore.yaml` into
  `results/timeloop/experiments/arch_sweep/`; `results/timeloop/search/` and its
  summaries are unchanged, and `run.sh` now refuses to overwrite a finished run.
  `make_arch.py` reproduces the baseline arch/ERT (identical `timeloop-model`
  stats on Conv1, Conv3, FC1). All runs pass `check_workload.py`. The larger
  search reproduces every baseline WS/OS cycle count, but WS has 7–9% less
  on-chip energy on Conv2/Conv3 and OS keeps 2.4% network on-chip advantage.
  8-bit Conv1 takes 13,824 cycles; two-axis FC1 4,352. 8x8 with 16 KiB GLB is
  the balanced point; 16x16 needs 128-bit ports (hand mappings reach the
  compute bound the mapper missed); BRAM weight residency cuts energy 66%. Row
  stationary was run on Conv2 only (24,576 cycles, higher on-chip energy) and
  not adopted; its other layers were stopped by request.

## Custom RTL

RTL-05 evidence: [simulation.json](../results/rtl_v2/simulation.json). From the first pixel to the
logits 1,584 cycles, from the last pixel 1,073, from the start of Conv1 1,070 (baseline: 80,974); 1,078 between images; 459,936 sums and
42,720 buffer words match. Seven reset cases pass.

RTL-06 evidence: [results.json](../results/rtl_v2/4ns/results.json), Vivado 2026.2 at 4 ns. WNS +0.107 ns, WHS +0.019 ns, no routing errors; 32,966 LUTs, 28,765 FFs,
72 BRAM36, 1,152 DSPs. Three images in the routed netlist return the golden logits; power uses the SAIF of the last two (99% of nets, confidence High): 3.192 W
total, 2.557 W dynamic; 0.0202 mJ per image at batch 1 (power x latency), 0.0138 mJ when streaming. Synthesis to routing used the [low-memory run](../optional/rtl_v2_lowmem/README.md), power the main flow.

RTL-08 evidence: [results.json](../results/rtl_v2_axi/results.json) and [simulation.json](../results/rtl_v2_axi/simulation.json). 1,078 cycles between images as for the core, 1,587
without overlap, 31,424 when the network is loaded for every image; 0.95 GB/s suffices. WNS +0.162 ns, WHS +0.023 ns, no routing errors; 34,922 LUTs, 31,859 FFs, 76 BRAM36,
1,152 DSPs; 3.256 W total. Six images in the routed netlist return the golden logits.

| ID | Task | Dependencies | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| RTL-01 | Output-stationary accelerator | H01, TL-05 | Run all five layers with banked memory and compare every sum, activation, pooled output and logit against checkpoint-derived fixtures | done |
| RTL-02 | Zero gating | RTL-01 | Compare enabled MAC writes and exact outputs with gating off and on | done |
| RTL-03 | Shared integer vectors | H02, H03 | Replay independently exported layer vectors with the agreed encoding | done |
| RTL-04 | FPGA implementation | RTL-02, target device agreement | Post-route timing, resources and input-driven SAIF power for both variants | done |
| RTL-05 | Complete [16x8x36 accelerator](../rtl_v2/README.md) | TL-10 | Pixels to logits for all five layers without preloaded intermediate data; every sum, buffer word and logit of test images 0-15 matches; back-to-back images, input pauses and resets covered | done |
| RTL-06 | Implementation of RTL-05 on the XCZU9EG | RTL-05, Vivado access | Fits the guideline; routed with WNS and WHS >= 0; power from the routed netlist with real images; `results.json` retained | done |
| RTL-07 | Baseline against RTL-05 | RTL-06, TL-09 | Same metrics and conventions for `rtl/` and `rtl_v2/`; estimates of the exploration compared with measured values. [Table](../rtl_v2/README.md) and [calibration](../results/timeloop/explore/calibration.md) exist; open until TL-09 settles the array size | in_progress |
| RTL-08 | [Memory interface](../experiments/11-rtl-v2/README.md#memory-interface) of RTL-05 | RTL-06 | Memory to memory through an AXI DMA with golden logits, also under stalls and a blocked output; bandwidth, latency, overlap and residency measured; routed with WNS and WHS >= 0; netlist check and SAIF power; core unchanged. Implementation: `dca2e67` on `rtl-v2-accelerator` | done |

[Reproduction](../rtl/README.md#reproduce-verification) and
[per-image counts](../results/rtl/simulation.csv). Verilator 5.020 matched
28,746 raw sums and 7,232 feature writes per image on 16 validation images
in each configuration. Both took 80,974 busy cycles per image. Gating reduced
enabled accumulator writes by 45.8%. Icarus 12.0 passed the first baseline
image and component checks. RTL-03: the exported H03 vectors (test images
0–15) pass with gating off and on, 80,974 cycles per image.

RTL-04 (Vivado 2026.2, `xczu9eg-ffvb1156-2-e`, 10 ns,
[gating0](../results/rtl/gating0), [gating1](../results/rtl/gating1)): WNS
+0.850 / +0.766 ns; 10,679 / 13,065 LUTs, 9,474 / 9,473 FFs, 15.5 BRAM tiles,
0 DSPs; 0.810 ms and 1,235 FPS per image from start to done, pixels already loaded. Power uses SAIF from the routed
funcsim netlist on one CIFAR-10 image (99% of nets, confidence High): 0.723 /
0.736 W total, 0.102 / 0.115 W dynamic, 0.585 / 0.596 mJ per image. Gating
raises dynamic power despite 45.8% fewer accumulator writes. Behavioral SAIF
matched only 2–3% of nets and is kept as `power_behavioral.rpt`.
