# Exploratory configurations

**Not verified designs.** Nothing here has been synthesized, placed or routed, and no figure here is a result. The measured designs are RTL V2
([results](../results/rtl_v2/4ns/results.json)) and the FINN designs `v2_resources` and `v2_throughput_optimized` ([results](../finn/README.md#implemented-designs)).

| Configuration | Idea | Evidence | Missing |
| --- | --- | --- | --- |
| [`rtl_hybrid.yaml`](rtl_hybrid.yaml) | Two RTL engines working on consecutive images: Conv1 and Conv2 on the first; Conv3, FC1 and FC2 on the second | Array cycles simulated on one image. Interval (616 cycles, 406,000 images/s), LUT, BRAM and DSP are **estimates** | Top level that connects the engines, synthesis, implementation, power |
| [`finn/v2_throughput_equal_4ns`](finn/v2_throughput_equal_4ns/folding.json) | Folding of `v2_throughput_equal` with a 4.0 ns clock instead of 3.7 ns | **Estimate** only: 1,158 cycles, 215,889 images/s | Hardware build, simulation, implementation, power |

`v2_throughput_optimized` replaced the second one: the same folding with the Conv2 weights in LUTs, routed at 3.0 ns.

The files are outside `configs/` and `finn/configs/` so that no script picks them up. To build the FINN folding, copy its directory to `finn/configs/` first.
