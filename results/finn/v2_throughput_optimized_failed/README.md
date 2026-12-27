# Failed first implementation of v2_throughput_optimized

**Not a result.** This design met timing, but every logit was wrong: Conv1 multiplied by zero. The valid design is in
[`v2_throughput_optimized`](../v2_throughput_optimized/results.json). There is deliberately no `results.json` here, so no table can include these figures.

| | Failed | Corrected |
| --- | ---: | ---: |
| Conv1 weight bits of value 1 in the routed design | 0 of 854 | 854 of 854 |
| Netlist simulation | 30 of 30 words wrong (6 frames) | 40 of 40 words correct (8 images) |
| Setup / hold slack at 3.0 ns | 0.401 / 0.007 ns | 0.409 / 0.007 ns |
| LUT / FF | 58,130 / 102,841 | 59,178 / 107,035 |
| BRAM36 / DSP | 11 / 770 | 11 / 770 |

**Diagnosis**

1. The output was the same for every image ([netsim.txt](netsim.txt)). Setting the Conv1 sums to zero in the integer model gives exactly these words, so all later layers were correct.
2. Conv1 has a weight memory of one word (1,728 bits). Vivado 2026.2 built it from registers and dropped the initial values, although it reported the weight file as read.
   All 1,728 outputs were tied to zero in the routed netlist. The RTL simulation reads the file itself and passed.
3. The synthesis checkpoint still held the complete Conv1 logic. Restoring the 854 initial values made the Conv1 unit alone return all 65,536 sums of four golden images.

The same synthesis checkpoint was then optimized, placed and routed again. [`weights.txt`](../v2_throughput_optimized/post_implementation/weights.txt) records the
checks; [finn/README.md](../../../finn/README.md#weight-memories-of-one-word) describes the repair.

[`timing.txt`](timing.txt) and [`utilization.rpt`](utilization.rpt) belong to the failed design.
