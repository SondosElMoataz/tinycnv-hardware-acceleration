#!/usr/bin/env bash
# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "for 11 I want you to pull branch rtl-v2-accelerator ... run it in Vivado (dont copy files just change it in expr11/README.md and write results inside expr11)"
# Runs the branch's own flow unchanged (rtl_v2/README.md, optional/rtl_v2_lowmem/README.md) at 4 ns.
# results/rtl_v2 and results/rtl_v2_lowmem are links into experiments/11-rtl-v2/results.
#   bash experiments/11-rtl-v2/run.sh
set -e
source ~/tools/Xilinx/2026.2/Vivado/settings64.sh
python3 rtl_v2/run.py simulate                         # Verilator: 16 golden images, pauses, resets
python3 optional/rtl_v2_lowmem/lowmem.py size          # synthesis (16 GB machine: low-memory flow)
python3 optional/rtl_v2_lowmem/lowmem.py synth         # placement and routing
mkdir -p build/rtl_v2/4ns results/rtl_v2/4ns
cp build/rtl_v2_lowmem/4ns/post_route.dcp build/rtl_v2/4ns/
cp build/rtl_v2_lowmem/4ns/reports_full/facts.txt results/rtl_v2_lowmem/4ns/*.rpt results/rtl_v2/4ns/
python3 rtl_v2/run.py power                            # routed netlist on real images, then power
python3 rtl_v2/run.py report                           # results/rtl_v2/4ns/results.json
