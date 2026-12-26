# FINN compilation plan

Goal: the FINN column of the course comparison, built from the shared W4A4 checkpoint on `xczu9eg-ffvb1156-2-e`, with
tuned folding, verified simulation, post-route timing and resources, and SAIF power.

The workflow runs from a portable package on a machine with licensed Vivado and Vitis 2026.2. It is independent of Timeloop and RTL development. It reads the exported model, the golden vectors
and one committed RTL result file, and writes only to `finn/`, `results/finn/` and `build/finn/`. Commands, setup and
conventions are in [finn/README.md](../finn/README.md).

## Tasks

| ID | Work | Depends on | Acceptance criteria | Status |
| --- | --- | --- | --- | --- |
| F01 | Execution environment | Target machine with Vivado and Vitis 2026.2, licence, Docker | `finn/run.sh check` ends with `Ready`; `toolcheck` and `test` pass on the target machine | in_progress |
| F02 | Graph conversion | F01 (container) | All layers become FINN hardware in one block; integer input and output; every parameter and all sums, codes and logits of 16 golden images equal the integer reference, in the container | in_progress |
| F03 | Folding exploration | F02 | Cycles and resources for two multiplier types over the cycle range; configurations matching the RTL's throughput and its resources; regenerated in the container | in_progress |
| F04 | Hardware generation and simulation | F01, F03 | C++ and stitched-IP RTL simulation return the golden logits; FIFO depths fixed; latency and initiation interval measured | pending |
| F05 | Implementation | F04 | Routed at 10 ns with WNS and WHS >= 0; timing and utilization reports retained | pending |
| F06 | SAIF power | F05 | The routed netlist returns the golden logits; power report uses its SAIF, with the matched-net share stated | pending |
| F07 | Results and paper input | F04-F06 | `results.json` retained with evidence labels; estimates compared with post-route values; comparison table and FINN paper section filled | pending |

**Order of builds.** `rtl_throughput_lut` first: it matches the RTL in throughput and also uses no DSPs. Then
`rtl_resources_lut` or `rtl_throughput_dsp` for the folding discussion. The `design_budget_*` points are comparison
partners for a larger RTL design, which now exists as [`rtl_v2/`](../rtl_v2/README.md): 1,584 cycles from first pixel to logits, 1,078 between images, 250 MHz, 1,152 DSPs. They have not been checked
against its measured size; do that before building one.

## Evidence so far

- **F02:** FINN's conversion steps ran on the real graph outside the container, with the pinned FINN and QONNX commits.
  All 21 accelerator nodes form one block. No parameter differs, and 16 golden images match in every sum, code and logit
  ([graph_checks.json](../results/finn/graph_checks.json)). The container run is outstanding.
- **F03:** 18 design points and five configurations ([folding.csv](../results/finn/estimates/folding.csv)), all analytical
  estimates.
- **Package:** `finn/package.sh` creates it with the pinned sources. Unpacked in another directory, with a stand-in for
  Docker, it passed source unpacking, tests, estimates, interruption and resumption, reporting and export. The hardware
  stages were exercised only with stub AMD tools, which tests their control flow and not the tools.
- **Not yet run:** the real container, `toolcheck`, and every step that calls Vivado or Vitis.

## Execution environment

| Item | Decision |
| --- | --- |
| Tool release | Vivado and Vitis 2026.2, the release of the RTL results. The FINN release supports the interfaces of releases after 2024.2 but is not reported as tested with 2026.2 ([evidence](../finn/README.md#tool-compatibility)) |
| Compatibility gate | `finn/run.sh toolcheck` must pass before any hardware build |
| Fallback | Vivado and Vitis 2024.2, for both designs |
| Development machine | Used for graph conversion, estimates and packaging only; it has no AMD tools |

## Risks

| Risk | Consequence | Response |
| --- | --- | --- |
| FINN fails with 2026.2 | F04 cannot run | Detected by `toolcheck` on toy designs; fall back to 2024.2 |
| Licence not visible in the container | F05 and F06 cannot run | `toolcheck` implements a toy design on the target part; host networking or `LICENSE_MAC` |
| Fallback to 2024.2 | The two designs are no longer directly comparable | Rerun the RTL implementation with 2024.2 |
| FINN release is an alpha | Generated hardware may be wrong | Accept only simulated results; v0.10.1 is a fallback, but needs its own tool versions and script changes |
| Unusual SIMD values (6, 18) from the estimator | Extra width converters | Compare with divisors of the channel count if FIFO sizing or timing is poor |
| Long netlist simulation | The RTL needed 13 minutes for 81,000 cycles; FINN needs several times as many | Run overnight; it restarts from the beginning if interrupted |
| Resource estimates are lower bounds | A "matched" design may exceed the RTL's budget | Decide on post-route values, then adjust the folding once |

## Course requirements

| Requirement | Covered by |
| --- | --- |
| Docker flow: QONNX cleanup, streamlining, HLS/RTL layer conversion, IP stitching | F01, F02, F04 |
| PE/SIMD tuned to the RTL's resources or throughput, not the default | F03 (both) |
| Functional check with rtlsim or C++ emulation on CIFAR-10 samples | F04 (both) |
| Synthesis and implementation on the same part as the RTL | F05 |
| Latency from simulated cycles x post-route period, WNS >= 0 | F04, F05; enforced by the report |
| SAIF from real CIFAR-10 inputs | F06 |
| Accuracy, clock, latency, FPS, power, energy, GOPS/W, LUT/FF/BRAM/DSP | F07 |
| Paper: streamlining, folding choice, streaming against layer-reused structure | F07 |
