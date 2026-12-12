#!/usr/bin/env bash
# Run from the repository root after generating the checkpoint fixtures.
set -euo pipefail
# A missing $readmemh file may only warn and leave old data in the simulator.
check_words() {
    if [[ ! -f "$1" ]] || [[ $(wc -l < "$1") -ne "$2" ]]; then
        echo "Missing or incomplete $1. Regenerate the checkpoint fixtures." >&2
        exit 1
    fi
}
check_words build/rtl/weights.hex 11254
check_words build/rtl/thresholds.hex 2816
for i in {0..15}; do
    check_words "build/rtl/${i}_pixels.hex" 3072
    check_words "build/rtl/${i}_expected.hex" 28746
    check_words "build/rtl/${i}_outputs.hex" 7232
done

for bench in tb_pe tb_folded_activation tb_dual_port_ram tb_postprocess; do
    iverilog -g2012 -Wall -s "$bench" -o "build/$bench.vvp" -f rtl/files.f "rtl/tb/$bench.sv"
    vvp "build/$bench.vvp"
done
for gate in 0 1; do
    dir="build/os$gate"
    verilator --binary -j 4 --timing -Wall --top-module tb_tinycnv_top \
        "-GZERO_GATING=1'b$gate" --Mdir "$dir" -f rtl/files.f rtl/tb/tb_tinycnv_top.sv
    "$dir/Vtb_tinycnv_top" +IMAGES=16
    # Exported golden vectors from the integer model (CIFAR-10 test images).
    "$dir/Vtb_tinycnv_top" +IMAGES=16 +DIR=artifacts/seed42-v1/hw
done
