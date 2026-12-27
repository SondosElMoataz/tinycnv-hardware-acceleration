# Technical requirements

The [CMP627 project specification](../CMP627_DNN_Hardware_Acceleration_Project.pdf)
defines the architecture, evaluation and deliverables. This document records the
constraints and interpretation issues relevant to implementation.

## Model and numerical behavior

- CIFAR-10 input: 32 x 32 x 3 unsigned 8-bit RGB.
- Three 3x3 convolutions, stride 1, padding 1, with 16, 32 and 64 output
  channels. Each is followed by BatchNorm, ReLU and 2x2 stride-2 MaxPool.
- Flatten 64 x 4 x 4 features to 1024, then FC 64 with BatchNorm/ReLU and
  FC 10 output logits.
- Brevitas QAT: signed 4-bit weights and unsigned 4-bit hidden activations;
  16- or 32-bit integer output logits. The Week 12 checkpoint minimum is 78%
  test accuracy; the overview describes a 78-82% target.
- Use a shared trained checkpoint across GPU, RTL and FINN. Export PyTorch
  weights, integer `.hex`/`.mem` weights, per-layer golden vectors and a cleaned
  QONNX graph. Fold BatchNorm into integer scale/bias or threshold operations.

The specification does not fix preprocessing, training hyperparameters, layer
biases, scale granularity, rounding, saturation or accumulator widths. Record
these choices with experimental configurations. Exported artifacts must define
tensor layouts, flatten order, quantization parameters and weight packing so
that RTL and FINN can reproduce the reference outputs.

The model workstream's current numerical choices are recorded in
[configs/model.yaml](../configs/model.yaml). Deployment encodings remain open;
the folding reference below does not establish verified hardware behavior.

### BatchNorm folding reference (H01)

The CPU compiler in `model.folding` preserves the checkpoint's W4 codes and
learned scales. It does not multiply BatchNorm into weights and re-quantize them.
For a bias-free layer, let `A = sum(q_input * q_weight)`, input/weight/output
scales be `s_x`, `s_w`, `s_y`, and frozen BatchNorm parameters be gamma, beta,
mean and variance. Compute offline in binary64:

```text
alpha = gamma / sqrt(variance + epsilon)
gain = s_x * s_w * alpha / s_y
offset = (beta - mean * alpha) / s_y
q_output = clamp(round_to_nearest_ties_to_even(gain * A + offset), 0, 15)
```

Each channel compiles 15 integer thresholds and a direction `d = sign(gain)`
(use +1 for zero). Set `q_output = count(d * A >= threshold[k])`, k=1..15.
For nonzero gain, the boundary is `(k - 1/2 - offset) / abs(gain)`: use its
ceiling for even k, and floor plus one for odd k. Exact rational arithmetic
on the compiled binary64 coefficients resolves half-code ties. Zero slopes
produce the saturated rounded constant offset. Negative gamma reverses the
comparison direction, not the weight codes. Pooling stays after activation;
it must not be commuted across a negative BatchNorm slope.

For unsigned inputs bounded by Q, each channel has the conservative domain
`-B <= A <= B`, `B = Q * sum(abs(q_weight))`. Thresholds below -B or above B
use -B/B+1 sentinels. Input Q is 255 for Conv1, 15 otherwise. The five worst-case
dot-product bounds are 48,195, 15,120, 30,240, 107,520 and 6,720. Signed 32-bit
accumulation suffices; overflow/wrapping is forbidden. Host audit uses int64.
Hidden codes remain unsigned 4-bit; padding is integer zero, pooling is max,
and flatten order stays CHW. H02 must validate the full integer path and FC2's
signed 32-bit raw sums with common logit scale `s_x * s_w`.

This is a folding reference contract, not an approved memory/bus encoding.
Threshold application uses integers only; compilation uses floating point.
Binary64 reassociation and FP32 Brevitas kernels are not generally bit-equivalent.
The audit records per-stage activation-code disagreements on identical Brevitas
inputs and checks pre-activation values with `rtol=5e-5`, `atol=2e-5`. It does
not feed integer stage outputs through the whole network or establish accuracy.
H02/H03 must resolve/quantify differences before vectors are called hardware
goldens; H04 must separately validate QONNX behavior. Shared layouts, packing,
storage widths and export acceptance remain listed in [PLAN.md](PLAN.md).

## Analysis and evaluation

- Analyze all five compute layers: parameters, MACs/FLOPs, compulsory memory
  traffic, operational intensity, Roofline ceilings and Amdahl speedup limits
  for convolution versus convolution plus FC. Distinguish FP32, packed W4A4
  and byte-stored INT8 traffic assumptions.
- Benchmark all 10,000 CIFAR-10 test images at batches 1 and 64. Report accuracy,
  CUDA-event latency, throughput and measured GPU power. Identify actual kernel
  precision; W4A4 simulation is not evidence of native packed 4-bit execution.
- Compare at least two Timeloop/Accelergy dataflows on Conv2/Conv3 to justify
  RTL tiling, PE count and memory organization. The RTL requires a PE array,
  local register files, banked or double-buffered global memory, control/address
  generation and bit-accurate verification for every layer.
- Implement and ablate at least one specialization: sparsity gating/skipping,
  low-bit or shift-only arithmetic, or DSP48E2 packing.
- Explore FINN PE/SIMD folding and match either the custom RTL resource budget
  or throughput. Verify the generated design using rtlsim or C++ emulation.
- Implement both FPGA designs on the same exact device. The recommended part
  is `xczu9eg-ffvb1156-2-e` on ZCU102; physical-board measurements are optional.
  The specification names Vivado 2024.2 or later; record the actual compatible
  FINN revision and tool versions used.
- Use measured simulation cycles and post-route clock period with WNS >= 0.
  Generate SAIF activity from real CIFAR-10 inputs for FPGA power estimates.
  Explain GPU board-level versus FPGA chip-level power boundaries.
- Report precision, accuracy, frequency, latency, throughput, power, energy per
  inference, GOPS/W, FPGA LUT/FF/BRAM/DSP usage and GPU VRAM/SM utilization as
  required by the specification's comparison matrix.

For the sparsity track, the brief allows weight pruning (at least 50% sparsity)
and/or ReLU activation sparsity. The low-bit track permits power-of-two weights
or W4A4 Conv1/FC2 with W1A1 Conv2/Conv3, with accuracy drop below 2%. The DSP
track requires safe guard bits and chain-length overflow management when packing
MACs, or double-pumped DSP clocks.

For reproducibility, retain configurations, seeds, checkpoint identifiers,
software/hardware versions, commands and measured results. Define warmup,
repetitions, timing boundaries, data-transfer inclusion, power sampling and
operation-count conventions with the benchmark methodology.

## Deliverables and interpretation issues

Week 12 includes the trained checkpoint, workload/Roofline analysis, GPU results,
Timeloop models and all-layer bit-accurate RTL verification. Week 14 includes
tuned FINN compilation, both designs' post-implementation timing/resource/SAIF
power reports, a reproducible repository, a 6-8 page IEEE two-column paper and
a live defense/demo. The paper must cover workload characterization, RTL and
Timeloop design, FINN folding, and the three-way evaluation.

The following require clarification before affected results are finalized:

- The title calls TinyCNV a four-layer model, but the architecture table lists
  three convolutions and two FC layers, and the analysis requires five layers.
  Follow the explicit layer table unless the instructors specify otherwise.
- Precision-changing or pruned specializations can conflict with the shared
  checkpoint requirement. Establish how specialized variants and their accuracy
  are compared; do not silently substitute a different workload.
- The GPU matrix permits W4A4 simulation; confirm its acceptance if native
  low-bit execution is expected elsewhere in the assessment.
- Calendar submission dates are not specified. The two milestone names are
  distinct from the four execution phases; Week 12 already includes RTL work.
