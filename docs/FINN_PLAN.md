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
| F02 | Graph conversion | F01 (container) | All layers become FINN hardware in one block; integer input and output; every parameter and all sums, codes and logits of 16 golden images equal the integer reference, in the container | done |
| F03 | Folding exploration | F02 | Cycles and resources for two multiplier types over the cycle range; configurations matching the throughput and the resources of RTL V2 and of the baseline; regenerated in the container | in_progress |
| F04 | Hardware generation and simulation | F01, F03 | C++ and stitched-IP RTL simulation return the golden logits; FIFO depths fixed; latency and initiation interval measured | done |
| F05 | Implementation | F04 | Routed at 4 ns (partners of RTL V2), or at a documented longer period, with WNS and WHS >= 0; timing and utilization reports retained | done |
| F06 | SAIF power | F05 | The routed netlist returns the golden logits; power report uses its SAIF, with the matched-net share stated | done |
| F07 | Results and paper input | F04-F06 | `results.json` retained with evidence labels; estimates compared with post-route values; comparison table and FINN paper section filled | in_progress |

**Order of builds.** `v2_resources` first: it meets the course requirement of a matched folding and is the smaller design. Then `widecheck`, and
`v2_throughput` or `v2_throughput_narrow`. If the tools fail on these, `rtl_throughput_lut` is the smallest test of the whole flow.
[Estimates and reasons](../finn/README.md#partners-of-rtl-v2).

## Evidence so far

- **F02:** FINN's conversion steps ran on the real graph outside the container, with the pinned FINN and QONNX commits.
  All 21 accelerator nodes form one block. No parameter differs, and 16 golden images match in every sum, code and logit
  ([graph_checks.json](../results/finn/graph_checks.json)). The container run is outstanding.
- **F03:** 24 design points and six configurations ([folding.csv](../results/finn/estimates/folding.csv)), all analytical estimates. The three
  partners of RTL V2 passed the graph checks with 16 golden images at 4 ns, outside the container with the pinned FINN sources.
- **F03, second search:** four further candidates minimize LUTs within the BRAM and DSPs of RTL V2 and shorten the latency of one image
  ([reasons and build order](../finn/README.md#second-search-luts-block-ram-clock-and-latency)). Each passed the graph checks with 16 golden images. The LUT and latency models
  were checked against the routed `v2_resources`: 0.81 of the LUTs and 0.94 of the latency estimated by the second search.
- **F04-F06:** `v2_resources` (79,567 images/s, 2.98 W) and `v2_throughput_optimized` (288,101 images/s, 7.41 W) are routed, and their netlists return the golden logits of 4 and 8 images
  ([results](../finn/README.md#implemented-designs)). The first implementation of the second design lost its Conv1 weights and was corrected from its synthesis checkpoint
  ([failure and repair](../results/finn/v2_throughput_optimized_failed/README.md)).
- **F07:** the comparison table holds both designs; the paper section is outstanding.
- **Container:** the graph checks, simulations and syntheses of both designs ran in it, and all of `v2_resources`. The corrected implementation, its netlist simulation and power ran on the
  host with the same Vivado release, so the current scripts still need one complete run in the container.
- **Changed stages:** staged implementation, resumption and the clock override ran with stand-ins for the AMD tools; the stream testbench ran in Verilator on a toy design.
- **Package:** `finn/package.sh` creates it with the pinned sources. Unpacked in another directory, with a stand-in for
  Docker, it passed source unpacking, tests, estimates, interruption and resumption, reporting and export. The hardware
  stages were exercised only with stub AMD tools, which tests their control flow and not the tools.
- **Not yet run:** the exploration in the container (F03). `finn/run.sh check` ends with `Ready` and `toolcheck` reached its last step; no record of `finn/run.sh test` in the container was kept (F01).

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
| Long netlist simulation | RTL V2 took about 80 minutes, mostly to list its signals | Run in tmux; it restarts from the beginning if interrupted |
| LUT estimate is a rough model | `v2_resources` may exceed RTL V2 (0.89x estimated) | Decide on post-route values, then adjust the folding once |
| 4 ns is not reached | No result at 250 MHz | Implement the same hardware at 5 ns with `IMPLEMENT_NS`; report both clocks |
| Vivado runs out of memory (15 GiB) | Build stops | Stages are separate processes with checkpoints; repeat the command, one build at a time |
| Weight stream over 512 bytes is refused | `v2_throughput` cannot be stitched | `widecheck` beforehand; `v2_throughput_narrow` |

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
