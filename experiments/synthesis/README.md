<!-- AI-written: Claude Opus 5.6 (claude-opus-5-6). Prompt: "Ensure the repository contains or clearly references the necessary implementation files, configurations, results and reproduction instructions." -->
# Synthesis experiments

RTL blocks shared by RTL V2 and experiment 12, with their Vivado runs. The full description and the RTL without packing are at `12b0634` on `rtl-v2-accelerator`
(`git show 12b0634:experiments/synthesis/README.md`).

- Finished: the [packing ablation](../11-rtl-v2/README.md#dsp-packing-ablation), reports in [results/synthesis](../../results/synthesis).
- Not run: the other 14 synthesis runs (array sizes, LUT multipliers, products unpacked one by one).
