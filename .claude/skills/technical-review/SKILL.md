---
name: technical-review
description: Review TinyCNV changes or components for correctness, quantization, cross-platform consistency, experimental validity and maintainability. Use for technical reviews, not routine implementation tasks.
---

# Technical review

Follow [AGENTS.md](../../../AGENTS.md). Review in read-only mode unless the user
explicitly requests fixes. Do not edit implementation, configurations, results
or documentation, install dependencies, or start training/hardware builds as
part of an ordinary review. Run bounded checks in the existing environment;
direct generated output to temporary storage and avoid overwriting artifacts.

## Establish scope

1. Inspect working-tree status, staged and unstaged diffs, and relevant untracked
   files. Use the requested comparison base; if none is given, review current
   changes and state that scope. Do not reset or stage work.
2. Read [technical requirements](../../../docs/requirements.md), relevant source
   specification sections, affected implementations, callers, configurations and
   existing tests before reporting findings. Distinguish mandated behavior from
   proposals and unresolved interpretations. Do not flag an unimplemented future
   phase as a defect unless it is required by the reviewed deliverable.
3. Trace shared artifacts and interfaces across affected platforms. Check
   framework-specific APIs against installed versions or official documentation;
   do not infer export compatibility from successful imports.

## Examine relevant concerns

Apply the following to the reviewed scope; explain material omissions rather
than forcing a finding in each category.

| Concern | Evidence to examine |
| --- | --- |
| Functional and mathematical correctness | Layer shapes, flatten order, padding/stride/pooling, equations, units, indexing, MAC/FLOP counts and boundary cases; compare calculations with independent derivations or references. |
| Requirement compliance | Explicit architecture, precision, checkpoint, specialization and deliverable constraints; separate course requirements from optional targets. |
| Numerical correctness | Signed ranges, scale/zero-point conventions, rounding, clipping, saturation, bias/accumulator widths, overflow bounds, BatchNorm folding and output logits. |
| PyTorch, RTL and FINN compatibility | Checkpoint identity, preprocessing, tensor layouts, weight packing, integer interpretation, QONNX operators and folding; compare per-layer golden outputs under stated exactness/tolerances. |
| ML methodology and reproducibility | Train/validation/test separation, leakage, checkpoint selection, seeds, evaluation mode, data/configuration identifiers, dependency/tool versions and reproducible commands. |
| Benchmark accuracy and fairness | Actual precision versus fake quantization; CUDA synchronization/events, warmup/repetitions, sample counts, batch/transfer boundaries, throughput/latency units, power sampling and energy integration. For FPGA claims, examine device equality, folding match, post-route timing/slack and input-driven SAIF; distinguish chip and board power. |
| Simplicity and maintainability | Concrete risks from unnecessary indirection, duplicated logic, misleading names or comments, and fragile interfaces; avoid preference-only rewrites. |
| Documentation | Correct commands, relative links, numerical conventions and limitations; preserve attribution and measured evidence while checking consistency with code/configuration. |
| Test adequacy | Relevant regressions, independent oracles, numerical limits, artifact round trips and cross-platform checks; shape-only tests do not establish bit accuracy. |

## Verify candidate findings

- Confirm the triggering conditions, exact file/line and consequence. Inspect
  surrounding code and tests for guards or intentional behavior before reporting.
- Prefer a minimal reproduction, failing existing test, golden-vector mismatch
  or explicit mathematical counterexample. Do not alter tracked files to obtain
  evidence; report proposed regression tests separately when needed.
- Select bounded tests/lint/simulations for the affected behavior using installed
  tools. Avoid environment-sync commands during read-only review; for example,
  use `uv run --no-sync` for the environment already selected. Inspect commands
  for side effects first. Missing GPU/toolchains or artifacts limit conclusions;
  they are not proof of an implementation bug.
- Keep untested assumptions and clarification questions separate from verified
  defects. Missing required verification can itself be a finding when the
  deliverable claims correctness without the necessary evidence.

## Report

Order actionable findings by severity:

- **Critical:** Invalid results, fundamental correctness problems or violated
  project requirements.
- **Major:** Significant bugs, numerical inconsistencies, missing verification
  or compatibility issues.
- **Minor:** Maintainability or documentation issues with practical consequences.

For each finding, provide `Severity — title`, a repository file and line
reference (`path:line`), supporting evidence, potential impact and a specific
recommended correction. Keep references narrow; never invent line numbers.
For missing behavior, cite the nearest relevant implementation, test or claim.

Finish with a short record of checks performed and their outcomes, checks not
performed or blocked and why, and unresolved assumptions. State the limits of
verified correctness. If no actionable findings are supported, say so without
manufacturing issues or implying that untested platforms have passed.
