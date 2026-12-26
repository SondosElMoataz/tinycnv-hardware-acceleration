# FINN dataflow accelerator

Compiles the retained [W4A4 QONNX graph](../artifacts/seed42-v1/qonnx/tinycnv_w4a4.onnx) into a streaming
accelerator for `xczu9eg-ffvb1156-2-e`. [`run.sh`](run.sh) drives every stage in FINN's Docker container, from this
repository or from a self-contained package. Status and acceptance criteria are in the
[FINN plan](../docs/FINN_PLAN.md).

## Command sequence

```bash
# On a machine with the repository and network access
finn/package.sh                              # dist/tinycnv-finn-<date>.tar.gz and its .sha256

# On the target machine
sha256sum -c tinycnv-finn-<date>.tar.gz.sha256
tar -xzf tinycnv-finn-<date>.tar.gz && cd tinycnv-finn-<date>
cp finn/site.env.example finn/site.env       # edit: tool path, licence, build directory
finn/run.sh fetch                            # unpack the pinned sources
finn/run.sh check                            # everything except the image must be ok
finn/run.sh image                            # build the FINN image (large download)
finn/run.sh check                            # must end with "Ready"
finn/run.sh toolcheck                        # Vivado and Vitis with FINN on toy designs; all must pass
finn/run.sh test                             # correctness tests of the graph conversion

tmux new -s finn                             # keeps the build alive when the connection drops
finn/run.sh estimate base                    # 16 golden images against the integer reference
finn/run.sh explore                          # optional: regenerates finn/configs/ and the estimates
finn/run.sh estimate  rtl_throughput_lut     # conversion, checks, analytical estimates
finn/run.sh hardware  rtl_throughput_lut     # C++ simulation, HLS and IP, FIFO sizing, RTL simulation
finn/run.sh implement rtl_throughput_lut     # synthesis, placement, routing
finn/run.sh power     rtl_throughput_lut     # netlist simulation with SAIF, power
finn/run.sh report    rtl_throughput_lut     # result directory
finn/run.sh export                           # dist/finn-results-<date>.tar.gz

# Back in the repository root
tar -xzf finn-results-<date>.tar.gz          # unpacks into results/finn/
```

`finn/run.sh all <config>` runs the five build stages in order. Repeat them for `rtl_resources_lut` or
`rtl_throughput_dsp` to compare foldings.

## Tool compatibility

Pinned in [versions.env](versions.env): FINN v1.0.0-alpha (`38c42bf`) with its own container (Ubuntu 22.04,
Python 3.10), and Vivado and Vitis **2026.2**.

**2024.2 is not strictly required.** FINN's build check calls 2022.2 and 2024.2 its stable versions and prints a notice for
others, but does not stop. No source found reports this FINN release tested with 2026.2, so compatibility rests on the
following evidence until `toolcheck` has passed on the target machine:

| Interface | FINN v1.0.0-alpha | 2026.2 |
| --- | --- | --- |
| Install layout | Uses `<root>/<release>/{Vivado,Vitis}` after 2024.2 | Checked by `check` |
| HLS command | Uses `vitis-run --mode hls --tcl` after 2024.2 | [Documented](https://docs.amd.com/r/en-US/ug1702-vitis-accelerated-reference/vitis-run-Command) |
| HLS headers and C++ simulation libraries | Taken from Vitis since 2024.2 | Presence tested by `check`, use by `toolcheck` |
| XSim kernel | Library name used since 2024.2 | Tested by `toolcheck` |
| HLS library (`finn-hlslib`) | Has a code path for 2024.2 and later | Not confirmed; tested by `toolcheck` |
| Container OS | Ubuntu 22.04 | 22.04.4 and 22.04.5 are [supported by Vivado](https://docs.amd.com/r/en-US/ug973-vivado-release-notes-install-license/Supported-Operating-Systems) |
| Implementation, SAIF, power | Own Tcl scripts | The same commands produced the [RTL results](../results/rtl/gating0) with 2026.2 |

FINN's later development branch lists one known problem that starts with 2026.2: Vitis preloads its GCC 12 C++ runtime
into Python, which breaks extensions built with GCC 13 or newer. The container uses GCC 11, so it should not be affected.

Using 2026.2 also keeps the comparison consistent, because the committed RTL results come from the same release.

**When 2024.2 is needed:** if `toolcheck` fails in `hls`, `cppsim` or `xsi` for a reason other than licence or
installation. See [Fallback to 2024.2](#fallback-to-20242).

## Target machine

| Item | Requirement |
| --- | --- |
| System | x86-64 Linux or WSL 2; a normal user, not root |
| Memory | 16 GB minimum; the default is one parallel job per two cores and 8 GB |
| Disk | About 15-20 GB for the image (estimate) and 40 GB for builds, on a Linux file system. Under WSL do not use `/mnt/c` |
| Vivado **and** Vitis 2026.2 | With Zynq UltraScale+ MPSoC devices. Vivado alone is not enough: every configuration has HLS layers |
| Licence | Must cover XCZU9EG |
| Network | For the image build. FINN's container also runs `pip` at every start, so keep the connection during builds |

XRT and board files are not needed. They serve Alveo cards and board bitstreams; `run.sh` gives FINN's container an empty
XRT setup script, because the container stops when it finds Vitis without XRT.

### Docker

Install [Docker Engine](https://docs.docker.com/engine/install/ubuntu/) and allow
[non-root use](https://docs.docker.com/engine/install/linux-postinstall/). Members of the `docker` group have root-level
privileges.

```bash
sudo usermod -aG docker "$USER"    # log out and in afterwards
docker run --rm hello-world
```

To avoid building the image on a second machine with the **same user name and user ID**, copy it:

```bash
tag=$(cd build/finn/src && ./run-docker.sh print-tag)   # or $FINN_BUILD_ROOT/src
docker save "$tag" | gzip > finn-image.tar.gz           # source machine
docker load < finn-image.tar.gz                         # target machine
```

### Settings

All paths are set in `finn/site.env`; variables in the shell take precedence. No path may contain spaces.

| Variable | Default | Meaning |
| --- | --- | --- |
| `FINN_XILINX_PATH` | `/tools/Xilinx` | Directory that contains `2026.2/Vivado` and `2026.2/Vitis` |
| `XILINX_VERSION` | `2026.2` | Release of both tools |
| `XILINXD_LICENSE_FILE` | `*.lic` in `~/.Xilinx` | Licence file or `<port>@<server>` |
| `LICENSE_MAC` | unset | MAC address of a node-locked licence, for Docker Desktop only |
| `NUM_DEFAULT_WORKERS` | from cores and memory | Parallel jobs |
| `FINN_BUILD_ROOT` | `build/finn` | FINN sources, checkpoints and logs |
| `FINN_RESULTS_ROOT` | `results/finn` | Result directories |

The container uses the host's network so that a node-locked licence sees the host's MAC address.

### What toolcheck covers

| Check | Tests |
| --- | --- |
| `versions` | Vivado release and HLS headers |
| `hls` | HLS synthesis and IP export with FINN's commands and library |
| `cppsim` | C++ simulation with FINN's compiler flags |
| `xsi` | FINN's RTL simulation binding |
| `implementation` | Device data, licence, synthesis to routing on the target part |
| `netlist_saif`, `power` | Netlist simulation, SAIF and power report |

## Progress, failures and resumption

| Need | How |
| --- | --- |
| Progress | `finn/run.sh status`: completed steps, current step and state of each stage |
| Logs | `<build root>/<config>/logs/<stage>.log`; details in `hardware/build_dataflow.log` and `impl/vivado.log` |
| Resume | Run the same command again. `estimate` and `hardware` continue after the last completed FINN step, `implement` after synthesis, placement or routing. Finished stages are skipped. The netlist simulation in `power` starts over |
| Repeat a stage | Move away `<config>/hardware` **with** `sim` and `impl`, or only `<config>/impl` |

`<build root>/work` holds files that checkpoints refer to. Keep it until a configuration is finished.

| Message | Cause and action |
| --- | --- |
| `FINN ... not found` | Run `finn/run.sh fetch` |
| `FINN_DOCKER_PREBUILT=1 but ...` | Run `finn/run.sh image` |
| Licence error in `implementation` | Check `XILINXD_LICENSE_FILE`; with Docker Desktop set `LICENSE_MAC` |
| `The inputs changed since ...` | Model, configuration, scripts or tool release differ from the started build. Move the old build directory away |
| `differs from the integer reference` | The converted graph is wrong. Do not continue |
| `Simulation differs from the integer logits` | The generated hardware is wrong. Keep the build directory and compare with 2024.2 |
| Process killed during synthesis | Out of memory. Set `NUM_DEFAULT_WORKERS=1` and resume |
| `RTL simulation timed out` | Resume with a larger limit, for example `LIVENESS_THRESHOLD=1000000 finn/run.sh hardware <config>`, or examine the FIFO depths |
| `Timing is not met` | The report is refused. Choose another folding or a longer clock period in `versions.env` |
| `another process is working on` | A build of the same configuration is running |

## Results

`report` writes one directory per configuration. Each kind of evidence has its own subdirectory:

```text
results/finn/<config>/
  results.json            all metrics, labelled by evidence
  inputs/                 folding, specialization, versions and build fingerprint
  functional/             parameter and golden-vector checks
  analytical_estimate/    FINN formulas
  simulation/             cycle counts and final FIFO depths
  post_implementation/    timing, utilization, routing and power reports, netlist simulation output
  SHA256SUMS
```

`export` packs all of `results/finn` with paths relative to the repository root.

## Fallback to 2024.2

Install 2024.2 next to 2026.2; both can coexist.

1. Download the Linux web installer from
   [AMD 2024.2 development tools](https://www.amd.com/en/support/downloads/adaptive-socs-and-fpgas/development-tools/2024-2.html)
   (AMD account required).
2. Choose the product **Vitis**, which includes Vivado and Vitis HLS. FINN takes C++ simulation headers from
   `Vitis/2024.2`. Select only Zynq UltraScale+ MPSoC devices. The installer shows the required space; expect well above
   the 60-80 GB that third parties report for Vivado alone.
3. 2024.2 supports Ubuntu [up to 24.04](https://docs.amd.com/r/2024.2-English/ug973-vivado-release-notes-install-license/Supported-Operating-Systems).
   Batch installation: `./xsetup -b AuthTokenGen`, `./xsetup -b ConfigGen`, then
   `./xsetup -b Install -c <config-file> -a XilinxEULA,3rdPartyEULA`. Confirm the options with `./xsetup -h`.
4. The Standard edition [excludes XCZU9EG](https://docs.amd.com/r/2024.2-English/ug973-vivado-release-notes-install-license/Supported-Devices);
   the licence must cover this part in 2024.2 as well.
5. Set `XILINX_VERSION=2024.2` and a separate `FINN_BUILD_ROOT` in `finn/site.env`, then repeat from
   `finn/run.sh fetch`. The RTL design must then also be implemented with 2024.2 before the two are compared.

## Correctness

| Boundary | Treatment | Check |
| --- | --- | --- |
| Input scaling | The 8-bit quantizer equals a multiplication by 1/255 on pixel codes. It is replaced by that multiplication, which streamlining moves into the Conv1 thresholds. Hardware input: `uint8`, channel-last | All 256 codes give identical results; no multiplier remains |
| Flatten order | FINN streams 4 x 4 x 64 features channel-last, so FC1 weight rows are reordered from CHW to HWC | Weights equal the reordered reference; the unordered reference must fail |
| Integer logits | The final multiplication by `logit_scale` is removed. Hardware output: ten signed integers | The removed scale equals the exported one; logits equal the golden vectors |
| BatchNorm | Absorbed into thresholds | All 2,640 thresholds equal the integer reference |

The build stops at the first difference. FINN itself only prints `FAIL` when a simulation disagrees, so a separate step
checks its verification files.

[graph_checks.json](../results/finn/graph_checks.json) records zero mismatches for all parameters and for every sum,
code and logit of 16 test images. Because the parameters are identical, the design computes the same function as the
[integer model](../results/seed42-v1/integer-test.json) (81.62% on 10,000 images). C++ and RTL simulation must still show
that the generated hardware implements the graph.

## Folding exploration

[`explore.py`](flow/explore.py) covers nine reachable cycle targets for two multiplier types: `dsp` (FINN's RTL matrix unit)
and `lut` (its HLS matrix unit). For each target, every compute layer gets the cheapest PE x SIMD pair according to
FINN's estimators, and the other nodes follow. Table: [folding.csv](../results/finn/estimates/folding.csv).

**Analytical estimates** at 100 MHz:

| Configuration | Purpose | Cycles per image | FPS | LUT | BRAM36 | DSP |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `rtl_throughput_lut` | Throughput of the RTL (80,974 cycles), no DSPs like the RTL | 73,728 | 1,356 | 6,304 | 12.0 | 0 |
| `rtl_throughput_dsp` | The same with DSPs | 73,728 | 1,356 | 2,792 | 13.0 | 14 |
| `rtl_resources_lut` | Fastest within the RTL's 10,679 LUTs, 15.5 BRAM and 0 DSPs | 36,864 | 2,713 | 8,257 | 13.5 | 0 |
| `design_budget_lut` | Fastest within 35% LUT, 25% BRAM, 25% DSP | 2,304 | 43,403 | 66,007 | 77.5 | 0 |
| `design_budget_dsp` | The same with DSPs | 1,536 | 65,104 | 4,089 | 118.0 | 509 |

Resources are lower bounds: FIFOs are not included, and FINN reports zero LUTs for the pooling and padding nodes. The
match points use the [measured RTL baseline](../results/rtl/gating0/results.json); after an RTL change, run
`finn/run.sh explore --rtl <absolute path of results.json>`.

## Evidence and conventions

[`report.py`](flow/report.py) labels each group of results and refuses negative slack, failed simulations and missing
cycle counts, and an implementation by another Vivado release than the build.

| Label | Source | Use |
| --- | --- | --- |
| `analytical_estimate` | FINN formulas | Choosing foldings; never in the comparison table |
| `simulation` | Stitched-IP RTL simulation | Latency and initiation interval in cycles |
| `post_implementation` | Routed design at 10 ns | Slack, resources, SAIF power |
| `derived` | The two rows above | ms, FPS, mJ, GOPS/W |

- **Latency** is the time of one image through an empty pipeline. **Throughput** is one image per initiation interval.
  In a pipeline these are not reciprocal. RTL V2 also overlaps images, so compare its batch-1 figures with this latency and its steady state
  with this throughput ([comparison](../results/comparison.md)).
- **Energy** is reported twice: power x latency, as the course table defines it, and power x initiation interval, the
  cost per image when streaming.
- **Power** uses the routed netlist fed with CIFAR-10 test images, recorded over two whole images after the pipeline has
  filled. RTL V2 is recorded the same way; the baseline RTL figure covers one image including memory loading.
- **Implementation** uses the recipe of the RTL: out of context, 10 ns clock, physical optimization after placement.
