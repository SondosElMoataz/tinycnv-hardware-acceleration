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
finn/run.sh hardware  v2_resources           # conversion and checks, C++ simulation, IP, FIFO sizing, RTL simulation
finn/run.sh implement v2_resources           # synthesis, placement, routing; one Vivado process each
finn/run.sh power     v2_resources           # netlist simulation with SAIF, power
finn/run.sh report    v2_resources           # result directory
finn/run.sh widecheck                        # about a minute: which throughput partner can be built?
finn/run.sh all v2_throughput                # or v2_throughput_narrow, as widecheck says
finn/run.sh export                           # dist/finn-results-<date>.tar.gz

# Back in the repository root
tar -xzf finn-results-<date>.tar.gz          # unpacks into results/finn/
python3 -m analysis.benchmark_table          # adds the implemented designs to results/comparison.md
```

A clone works like the package; `fetch` then clones the pinned sources. `finn/run.sh all <config>` runs all stages of a configuration. Any
command can be repeated after an interruption and continues. Build one configuration at a time: Vivado needed up to 10.5 GiB for RTL V2, and
the FINN designs have not been measured. `finn/run.sh explore` regenerates `finn/configs/` and the estimates after `estimate base`; the
committed files need no rerun.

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

## Unattended builds

```bash
finn/build.sh check <config>    # Docker, tools, memory, disk, mains power, sleep lock; changes nothing
finn/build.sh start <config>    # check, then all stages in a detached tmux session; repeat to resume
tmux -L finn-build attach           # watch; leave with Ctrl-b d
```

The build blocks sleep and the lid switch, resumes twice after an interruption, stops at once when a stage computes wrong values (`FUNCTIONAL FAILURE`, exit code 3) and logs to `<build root>/<config>/logs/build.log`. It ends when the user logs out.

## Progress, failures and resumption

| Need | How |
| --- | --- |
| Progress | `finn/run.sh status`: completed steps, current step and state of each stage |
| Logs | `<build root>/<config>/logs/<stage>.log`; details in `hardware/build_dataflow.log` and `impl/vivado_<time>.log` |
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
| `FUNCTIONAL FAILURE: MVAU_...` | A weight memory is not built as expected; see [Weight memories of one word](#weight-memories-of-one-word) |
| `FUNCTIONAL FAILURE: the netlist outputs differ` | The routed design is wrong although the RTL simulation passed. Find the first wrong layer before building again |
| `activity covers only ...% of the nets` | The recorded names do not match the routed design; the power report is set aside as `power_low_coverage.rpt` |
| Process killed during synthesis | Out of memory. Set `NUM_DEFAULT_WORKERS=1` and resume |
| `RTL simulation timed out` | Resume with a larger limit, for example `LIVENESS_THRESHOLD=1000000 finn/run.sh hardware <config>`, or examine the FIFO depths |
| `Target of ... ns missed` | Not an error: the routed design is signed off at the shortest period it meets. `timing.txt` holds `target_period_ns` and `period_ns`; later stages use the latter |
| `Timing is not met` | Hold time is violated, or the implementation predates the automatic sign-off. Keep the hardware build and implement it again: `mv <build root>/<config>/impl <build root>/<config>/impl_old`, then `IMPLEMENT_NS=5.0 finn/run.sh implement <config>` |
| `another process is working on` | A build of the same configuration is running |

### Weight memories of one word

A matrix unit that uses all its weights in every cycle (Conv1 at 16 x 27 in `v2_throughput_optimized`) has a weight memory of one word. Vivado 2026.2 builds it from registers and loses the
values of `$readmemh`, although it reports the file as read. The layer then multiplies by zero, and only a simulation of the netlist shows it. Before optimization,
`implement.tcl` therefore sets the initial value of each such register from FINN's weight file, reads it back, and checks afterwards that no weight bit of value 1 is
tied to ground. A deeper memory in registers stops the build. `impl/weights.txt` records the checks, and `run.sh` refuses to continue or report a placed design without them.

To correct an implementation made before this check, keep its synthesis and repeat the rest. FINN's hardware stage and synthesis are not affected:

```bash
cd <build root>/<config>
mv impl impl_failed && mkdir impl && cp impl_failed/{post_synth.dcp,clock.xdc} impl/
finn/build.sh start <config>        # from the repository: restores the weights, places, routes, simulates, reports
```

### Switching activity

The bench compares the logits of the routed netlist with the golden ones, stops at the first wrong frame, and records activity for two whole images only after four
correct ones. It writes a VCD, which `flow/vcd2saif.py` converts: XSim's `log_saif` needs a list of all signals, which took 1 h 51 min for `v2_throughput_optimized`.
XSim's VCD renumbers buses to start at bit 0, so the converter takes the ranges from the netlist. On part of the Conv1 unit both methods name the same 31,951
signals and give equal toggle counts for 99.5% of them; in total the VCD holds 0.9% fewer toggles. A power report below 95% matched nets (as Vivado rounds it) is rejected.

| Design | Method | Matched nets |
| --- | --- | ---: |
| `v2_resources` | `log_saif` (`vivado/saif.tcl`) | 97,202 of 97,488 |
| `v2_throughput_optimized` | VCD, bus ranges as XSim writes them; rejected | 232,859 of 252,582 |
| `v2_throughput_optimized` | VCD, bus ranges from the netlist | 239,341 of 252,582 |

The correction changed the total power from 7.416 to 7.406 W. Of the 13,241 nets without activity, 12,952 belong to the weight memories and their unused loading port, where
Vivado assumes default activity. Declaring them static gives 7.22 W, so the reported 7.41 W is probably up to 2.6% too high.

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

[`explore.py`](flow/explore.py) covers twelve reachable cycle targets for two multiplier types: `dsp` (FINN's RTL matrix unit)
and `lut` (its HLS matrix unit). For each target, every compute layer gets the cheapest PE x SIMD pair according to
FINN's estimators, and the other nodes follow. Table: [folding.csv](../results/finn/estimates/folding.csv).

### Partners of RTL V2

[RTL V2](../rtl_v2/README.md) is the design to compare with: 250 MHz, 1,078 cycles between images, 1,584 cycles from first pixel to logits, 32,966 LUTs,
72 BRAM36, 1,152 DSPs. Both designs pack W4A4 products into DSPs. The FINN designs get the same 4 ns clock target, set in `clock_ns` of each configuration.

**Analytical estimates**; relative values are against the measured RTL V2:

| Configuration | Match | Cycles between images | FPS at 250 MHz | LUT | BRAM36 | DSP | Widest weight stream |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `v2_resources` | Fastest within the LUTs, BRAM and DSPs of RTL V2 | 3,072 | 81,380 (0.35x) | 29,482 (0.89x) | 8.5 (0.12x) | 255 (0.22x) | 192 bytes |
| `v2_throughput` | Closest throughput | 1,158 | 215,889 (0.93x) | 74,177 (2.25x) | 8.0 (0.11x) | 723 (0.63x) | 576 bytes |
| `v2_throughput_narrow` | The same with streams up to 512 bytes | 1,536 | 162,760 (0.70x) | 57,527 (1.75x) | 8.0 (0.11x) | 563 (0.49x) | 384 bytes |

- **The throughput of RTL V2 is out of reach at the same clock.** The padding and window units of Conv1 take the 34 x 34 padded pixels one by one,
  so no folding is faster than 1,158 cycles.
- **LUTs limit the resource match, not DSPs.** FINN's matrix unit adds the products of its DSPs in LUTs; RTL V2 adds them in the DSP cascade.
- **Weight streams.** AMD documents 512 bytes as the limit of AXI4-Stream IP ([PG085](https://docs.amd.com/r/en-US/pg085-axi4stream-infrastructure/Slave-Interface-Signal-Properties)).
  Whether it applies to the blocks FINN connects is unknown; `widecheck` tests it with a toy design.
- **Weight memories** of up to 64 words are placed in LUTs. In FINN's default they would fill 153 mostly empty block RAMs in `v2_throughput`.

The explorer corrects two of FINN's estimators: Conv1 packs three products per DSP because its inputs have 8 bits, not four, and the matrix units get LUTs, where FINN
reports none. The LUT correction is a rough model and decides which design counts as resource-matched, so **check the match again after routing**. FIFOs, width converters
and pools are not included.

### Second search: LUTs, block RAM, clock and latency

[`explore_v2.py`](flow/explore_v2.py) improves the method above, which takes the cheapest layer by share of the whole device. LUTs run out first against RTL V2, so
the second search minimizes LUTs, uses the BRAM and DSPs that RTL V2 has as limits, places every weight memory in LUTs or block RAM, counts width converters, and spends
remaining LUTs on FC1 and FC2. These two layers start on whole vectors: they do not limit throughput, but their cycles add to the latency of one image.

**Analytical estimates**, all designs under the same accounting ([candidates](../results/finn/estimates/v2_candidates.json), [all points](../results/finn/estimates/v2_search.csv)).
RTL V2 is measured. Latency is from the first pixel to the logits:

| Design | Clock | FPS | Latency | LUT | BRAM36 | DSP | Conv1 / Conv2 / Conv3 / FC1 / FC2 (PE x SIMD) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| RTL V2, measured | 4.0 ns | 231,911 | 6.3 us | 32,966 | 72 | 1,152 | |
| `v2_resources` | 4.0 ns | 81,380 (0.35x) | 28.9 us | 30,529 (0.93x) | 8 | 255 | 16x9 / 8x48 / 4x96 / 4x8 / 1x1 |
| **`v2_resources_latency`** | 4.0 ns | 81,380 (0.35x) | 20.7 us | 30,798 (0.93x) | 61 | 294 | 16x9 / 8x48 / 16x24 / 8x16 / 5x8 |
| **`v2_resources_fast`** | 4.0 ns | 108,507 (0.47x) | 24.6 us | 35,715 (1.08x) | 65 | 346 | 8x27 / 32x16 / 32x16 / 4x8 / 1x1 |
| `v2_throughput` | 4.0 ns | 215,889 (0.93x) | 14.2 us | 74,664 (2.26x) | 8 | 723 | 16x27 / 8x144 / 32x32 / 4x16 / 1x1 |
| **`v2_throughput_equal`** | 3.7 ns | 233,394 (1.01x) | 9.1 us | 75,561 (2.29x) | 71.5 | 770 | 16x27 / 8x144 / 32x32 / 8x16 / 2x32 |
| **`v2_throughput_narrow_latency`** | 3.7 ns | 175,957 (0.76x) | 10.9 us | 59,290 (1.80x) | 53 | 594 | 16x27 / 32x24 / 16x48 / 8x16 / 5x8 |

**Which one to build** follows from the routed `v2_resources`, which measures the error of the LUT model:

1. Its routed LUTs are at most 28,000: the model is not too low, and `v2_resources_fast` should fit within RTL V2. Otherwise build `v2_resources_latency`.
2. `widecheck` accepts 576 bytes: build `v2_throughput_equal`. Otherwise `v2_throughput_narrow_latency`, which does not reach the throughput of RTL V2.
3. Compare its `latency_cycles` with the 7,221 estimated here before quoting any latency of this table.

What limits the options:

- **Clock.** Equal throughput needs 3.72 ns or less at the 1,158-cycle floor. RTL V2 itself closes 4 ns with 0.107 ns of slack, so 3.7 ns is a risk; `IMPLEMENT_NS=4.0` implements
  the same hardware build more slowly. RTL V2 has not been implemented below 4 ns, so report both clocks.
- **Block RAM for weights** frees LUTs, but the FIFOs, sized during the hardware build, need memory too. `v2_throughput_equal` leaves 0.5 of the 72 BRAM36.
- **Intervals between 1,158 and 1,536 cycles** do not exist: no PE x SIMD pair of Conv2 or Conv3 gives them.
- **Not used:** two pixels per cycle (`M` of the window generator is not implemented in this release), DSPs at twice the clock (the adder trees would run at 500 MHz, and the
  implementation scripts support one clock), and weights compiled into HLS units (no estimate, long synthesis).

**Outcome.** The routed `v2_resources` uses 24,690 LUTs, 0.81 of the 30,529 in this table, and one image takes 6,822 cycles against 7,221 estimated. `widecheck`, run on the host, accepted 576 bytes. Only
`v2_resources` and `v2_throughput_optimized`, below, were built.

### Final configuration: v2_throughput_optimized

`v2_throughput_optimized` is the folding of `v2_throughput_equal` with the Conv2 weights in LUTs and a 3.0 ns target. It uses only standard FINN layers and settings, and its
estimated interval of 1,158 cycles is the lowest that this release supports for the network: the padding and window units of Conv1 take one pixel per cycle. Before the build, the
Conv2 and Conv3 units routed alone at 3.0 ns, and all other blocks met 3.0 ns in the routed `v2_resources`.

### Implemented designs

Cycles come from RTL simulation, all other values from the routed designs. RTL V2 for comparison:

| | [`v2_resources`](../results/finn/v2_resources/results.json) | [`v2_throughput_optimized`](../results/finn/v2_throughput_optimized/results.json) | [RTL V2](../results/rtl_v2/4ns/results.json) |
| --- | ---: | ---: | ---: |
| Clock period | 4.0 ns | 3.0 ns | 4.0 ns |
| Setup / hold slack | 0.633 / 0.004 ns | 0.409 / 0.007 ns | 0.107 / 0.019 ns |
| Interval / latency, cycles | 3,142 / 6,822 | 1,157 / 2,231 | 1,078 / 1,584 |
| Throughput | 79,567 images/s | 288,101 images/s | 231,911 images/s |
| Latency | 27.3 us | 6.69 us | 6.34 us |
| LUT / FF | 24,690 / 42,433 | 59,178 / 107,035 | 32,966 / 28,765 |
| BRAM36 / DSP | 17.5 / 255 | 11 / 770 | 72 / 1,152 |
| Power, total / dynamic | 2.98 / 2.34 W | 7.41 / 6.74 W | 3.19 / 2.56 W |
| Energy, power x latency | 81.2 uJ | 49.6 uJ | 20.2 uJ |
| Energy, power x interval | 37.4 uJ | 25.7 uJ | 13.8 uJ |
| Nets with recorded activity | 99.7% | 94.8% | 98.6% |
| Golden images correct in the routed netlist | 4 | 8 | |

`v2_throughput_optimized` has 1.24 times the throughput of RTL V2 and 1.87 times its energy per image when streaming.

**Failed and corrected implementation.** The first implementation of `v2_throughput_optimized` met timing but had lost the Conv1 weights, and all its logits were wrong. Its figures are not
results; [`v2_throughput_optimized_failed`](../results/finn/v2_throughput_optimized_failed/README.md) keeps the evidence. The table holds the corrected implementation, made from the same
synthesis checkpoint.

**Reproducibility.** For both designs, estimates, C++ and RTL simulation and synthesis ran in the FINN container. The placement, routing, netlist simulation and power of the corrected
design ran with the same scripts and Vivado 2026.2 directly on the host, so the current scripts have not yet completed an uninterrupted run in the container.

To repeat the search, open `finn/run.sh shell` and run the command in the header of `explore_v2.py`; `--reference` takes the post-route `results.json` of another RTL design.

### Partners of the baseline RTL

**Analytical estimates** at 100 MHz. Optional, and useful as a small first build:

| Configuration | Purpose | Cycles per image | FPS | LUT | BRAM36 | DSP |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `rtl_throughput_lut` | Throughput of the baseline (80,974 cycles), no DSPs like the baseline | 73,728 | 1,356 | 6,304 | 12.0 | 0 |
| `rtl_throughput_dsp` | The same with DSPs | 73,728 | 1,356 | 3,883 | 14.0 | 13 |
| `rtl_resources_lut` | Fastest within its 10,679 LUTs, 15.5 BRAM and 0 DSPs | 36,864 | 2,713 | 8,305 | 12.5 | 0 |

The match points come from the measured [baseline](../results/rtl/gating0/results.json) and [RTL V2](../results/rtl_v2/4ns/results.json).

## Evidence and conventions

[`report.py`](flow/report.py) labels each group of results and refuses negative slack, failed simulations and missing
cycle counts, and an implementation by another Vivado release than the build.

| Label | Source | Use |
| --- | --- | --- |
| `analytical_estimate` | FINN formulas | Choosing foldings; never in the comparison table |
| `simulation` | Stitched-IP RTL simulation | Latency and initiation interval in cycles |
| `post_implementation` | Routed design at the clock of the configuration | Slack, resources, SAIF power |
| `derived` | The two rows above | ms, FPS, mJ, GOPS/W |

- **Latency** is the time from the first input to the last logit of one image in an empty pipeline, the same boundary as the batch-1 latency of the RTL.
  **Throughput** is one image per initiation interval.
  In a pipeline these are not reciprocal. RTL V2 also overlaps images, so compare its batch-1 figures with this latency and its steady state
  with this throughput ([comparison](../results/comparison.md)).
- **Energy** is reported twice: power x latency, as the course table defines it, and power x initiation interval, the
  cost per image when streaming.
- **Power** uses the routed netlist fed with CIFAR-10 test images, recorded over two whole images after the pipeline has
  filled. RTL V2 is recorded the same way; the baseline RTL figure covers one image including memory loading.
- **Implementation** uses the recipe of the RTL: out of context, physical optimization after placement. RTL V2 partners run at 4 ns, baseline partners at 10 ns.
