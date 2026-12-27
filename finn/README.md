<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "Ensure the repository contains or clearly references the necessary implementation files, configurations, results and reproduction instructions." -->
# FINN dataflow accelerator

Both reported designs were built with the flow at `12b0634` on `rtl-v2-accelerator`; its `finn/README.md` has setup, commands, folding search and the repair of the weight memory.
The flow in this directory is the one of [experiment 13](../experiments/13-finn-baseline/README.md).

```bash
git worktree add ../tinycnv-rtl-v2 origin/rtl-v2-accelerator && cd ../tinycnv-rtl-v2
finn/run.sh all v2_resources        # Docker, Vivado and Vitis 2026.2; see finn/README.md there
```

## Implemented designs

| | [`v2_resources`](../results/finn/v2_resources/results.json) | [`v2_throughput_optimized`](../results/finn/v2_throughput_optimized/results.json) |
| --- | ---: | ---: |
| Clock, setup slack | 250 MHz, +0.633 ns | 333 MHz, +0.409 ns |
| Interval / latency, cycles | 3,142 / 6,822 | 1,157 / 2,231 |
| Images/s | 79,567 | 288,101 |
| LUT / FF / BRAM36 / DSP | 24,690 / 42,433 / 17.5 / 255 | 59,178 / 107,035 / 11 / 770 |
| Power; energy per image, streaming | 2.98 W; 37.4 uJ | 7.41 W; 25.7 uJ |
| Correct images in the routed netlist | 7 | 8 |

Folding, build settings and reports of each design are in its result directory (`inputs/`, `post_implementation/`).

## Weight memories of one word

Vivado dropped the initial values of the one-word Conv1 weight memory in the first throughput design. [The failed design](../results/finn/v2_throughput_optimized_failed/README.md) is kept as
evidence; the table holds the corrected one. Its placement, routing, netlist check and power ran outside the FINN container.
