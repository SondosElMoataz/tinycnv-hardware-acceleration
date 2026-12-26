#!/usr/bin/env bash
# Compatibility test of the installed Vivado and Vitis with the pinned FINN release, on toy designs.
# Runs in the container (finn/run.sh toolcheck). Every tool interaction of the FINN flow appears once.
set -uo pipefail
export TOOLCHECK=$FINN_ROOT_TINYCNV/finn/toolcheck
work=$FINN_BUILD_DIR/toolcheck
rm -rf "$work"
mkdir -p "$work"
cd "$work" || exit 1
failed=0

check() {
  local name=$1 start=$SECONDS
  shift
  if "$@" >"$name.txt" 2>&1; then
    printf 'PASS  %-14s %4d s\n' "$name" $((SECONDS - start))
  else
    printf 'FAIL  %-14s %4d s  log: %s\n' "$name" $((SECONDS - start)) "$work/$name.txt"
    tail -n 5 "$name.txt" | sed 's/^/        /'
    failed=$((failed + 1))
  fi
}

versions() {
  vivado -version | tee vivado_version
  grep -qF "v$XILINX_VERSION" vivado_version || { echo "expected Vivado $XILINX_VERSION"; return 1; }
  ls "$VITIS_PATH/include/ap_int.h" "$VITIS_PATH/include/hls_stream.h"
}

hls() {
  # The same choice as finn.util.hls.CallHLS
  if [[ "$XILINX_VERSION" > "2024.2" ]]; then
    vitis-run --mode hls --tcl "$TOOLCHECK/hls.tcl"
  else
    vitis_hls "$TOOLCHECK/hls.tcl"
  fi
  # FINN reads the IP from here; the tools' exit status alone is not reliable.
  ls hls_project/sol1/impl/ip/component.xml hls_project/sol1/impl/verilog/hls_top.v
}

cppsim() {
  # The flags of FINN's HLSBackend.compile_singlenode_code
  g++ -o cppsim "$TOOLCHECK/hls_top.cpp" -DTOOLCHECK_MAIN -I"$FINN_ROOT/deps/finn-hlslib" -I"$VITIS_PATH/include" \
    --std=c++17 -O3 -lz -fno-builtin -fno-inline \
    -Wl,-rpath,"$VITIS_PATH/lnx64/lib/csim" -L"$VITIS_PATH/lnx64/lib/csim" -lhlsmc++-GCC46 \
    -Wl,-rpath,"$VITIS_PATH/lnx64/tools/fpo_v7_1" -L"$VITIS_PATH/lnx64/tools/fpo_v7_1" -lgmp -lmpfr \
    -lIp_floating_point_v7_1_bitacc_cmodel &&
    ./cppsim | grep -x PASS
}

implementation() {
  vivado -mode batch -nojournal -nolog -source "$TOOLCHECK/implement.tcl" && ls counter.dcp counter_funcsim.v
}

netlist_saif() {
  xvlog counter_funcsim.v "$XILINX_VIVADO/data/verilog/src/glbl.v" &&
    xvlog -sv "$TOOLCHECK/tb_counter.sv" &&
    xelab tb_counter glbl -L unisims_ver -L secureip -debug typical -s counter_net &&
    xsim counter_net -tclbatch "$TOOLCHECK/saif.tcl" | tee xsim.txt &&
    grep -qx PASS xsim.txt && ls counter.saif
}

power() {
  vivado -mode batch -nojournal -nolog -source "$TOOLCHECK/power.tcl" && grep "Design Nets Matched" power.rpt
}

check versions versions
check hls hls
check cppsim cppsim
check xsi python "$TOOLCHECK/xsi_check.py"
check implementation implementation
check netlist_saif netlist_saif
check power power
if ((failed)); then
  echo "$failed check(s) failed: do not start a hardware build"
  exit 1
fi
echo "Vivado and Vitis $XILINX_VERSION work with FINN $FINN_TAG"
