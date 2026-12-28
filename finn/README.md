<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "Complete the missing mandatory course requirements and our engineering contributions in delivery. [...] Completing FINN methodology, verified results and reproduction instructions." Based on the README of the same path on main. -->
# FINN dataflow accelerator

Compiles the [W4A4 QONNX graph](../artifacts/seed42-v1/qonnx/tinycnv_w4a4.onnx) for `xczu9eg-ffvb1156-2-e` with FINN v1.0.0-alpha
in Docker and Vivado/Vitis 2026.2.

## Reproduce the two reported designs

They were built with the flow at commit `12b0634` of `rtl-v2-accelerator`, which has both configurations and the weight memory repair below.
The flow in this directory is an earlier one with `e12_max`; [experiment 13](../experiments/13-finn-baseline/README.md) uses it.

```bash
git worktree add ../tinycnv-finn 12b0634 && cd ../tinycnv-finn
cp finn/site.env.example finn/site.env       # edit: tool path, licence, build directory
finn/run.sh fetch                            # pinned FINN sources
finn/run.sh image                            # Docker image (large download)
finn/run.sh check                            # must end with "Ready"
finn/run.sh toolcheck                        # Vivado and Vitis with FINN on toy designs
finn/run.sh all v2_resources                 # resource match, 4.0 ns
finn/run.sh all v2_throughput_optimized      # throughput match, 3.0 ns
```

`all` runs estimate, hardware, implement, power and report; every stage can be repeated and resumes. The `finn/README.md` of that commit covers
requirements, settings, failures and the folding search. The current scripts have not completed one uninterrupted run in the container:
placement, routing, netlist simulation and power of `v2_throughput_optimized` ran with the same scripts on the host.

## Verified results

| | [`v2_resources`](../results/finn/v2_resources/results.json) | [`v2_throughput_optimized`](../results/finn/v2_throughput_optimized/results.json) |
| --- | ---: | ---: |
| Clock, setup / hold slack | 250 MHz, +0.633 / +0.004 ns | 333 MHz, +0.409 / +0.007 ns |
| Interval / latency, cycles (RTL simulation) | 3,142 / 6,822 | 1,157 / 2,231 |
| Images/s | 79,567 | 288,101 |
| LUT / FF / BRAM36 / DSP | 24,690 / 42,433 / 17.5 / 255 | 59,178 / 107,035 / 11 / 770 |
| Power, post-route | 2.98 W | 7.41 W |
| Energy per image, power x latency / streaming | 81.2 / 37.4 uJ | 49.6 / 25.7 uJ |
| Correct images: C++ and RTL simulation / routed netlist | 2 / 7 | 2 / 8 |

Each result directory holds the folding and build settings (`inputs/`) and the reports (`simulation/`, `post_implementation/`).
[graph_checks.json](../results/finn/graph_checks.json) shows that the converted graph equals the integer model. The 250 MHz build `e12_max` has only the
summary in experiment 13; its reports were not retained.

## Weight memories of one word

Vivado 2026.2 builds the one-word Conv1 weight memory of `v2_throughput_optimized` from registers and drops its initial values. The RTL simulation
passes, but the routed netlist gives wrong logits. The flow at `12b0634` restores and checks the values before placement. The
[failed first implementation](../results/finn/v2_throughput_optimized_failed/README.md) is kept as evidence and is not a result.

## Timing is not met

Keep the hardware build and implement it again with a longer period:
`mv <build root>/<config>/impl <build root>/<config>/impl_old`, then `IMPLEMENT_NS=5.0 finn/run.sh implement <config>`.
