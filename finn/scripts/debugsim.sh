#!/usr/bin/env bash
# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "run one-frame solution can we run debugging mode like to
# invistgate or have more logs to investiage"
# Simulates one frame on the stitched RTL and on the routed netlist, dumping every stream between the FINN layers
# (streams.vcd, and waves.wdb for the xsim GUI), then compares the streams. Runs in the container.
# Arguments: <build directory> <finn directory>. Output: <build>/debug/{rtl,netlist}/ and <build>/debug/compare.txt.
set -uo pipefail
BUILD=$1 FINN=$2
for kind in rtl netlist; do
  dir=$BUILD/debug/$kind
  mkdir -p "$dir" && cd "$dir"
  echo "== $kind: compile $(date +%T)"
  if [ -d xsim.dir/snap ]; then
    echo "already compiled; delete $dir to compile again"
  elif [ $kind = rtl ]; then
    # FINN lists shared sources once per layer: keep the first copy of each file name, packages first.
    awk -F/ '!seen[$NF]++' "$BUILD/hardware/stitched_ip/all_verilog_srcs.txt" >srcs.txt
    # Compiled the way FINN's rtlsim does (finn_xsi/adapter.py): a .prj file and xelab -relax.
    { grep '_pkg\.sv$' srcs.txt; grep -v '_pkg\.sv$' srcs.txt; } | grep -v '\.vh$' |
      sed -E 's/^(.*\.sv)$/sv work \1/; s/^(.*\.v)$/verilog work \1/' >rtl.prj
    echo "verilog work $XILINX_VIVADO/data/verilog/src/glbl.v" >>rtl.prj
    echo "sv work -i $BUILD/sim $FINN/vivado/tb_finn_stream.sv" >>rtl.prj
    xelab work.tb_finn_stream work.glbl -relax -prj rtl.prj -L xpm -L unisims_ver -debug typical -s snap >xelab.txt
  else
    xvlog "$BUILD/impl/funcsim.v" "$XILINX_VIVADO/data/verilog/src/glbl.v" >xvlog.txt
    xvlog -sv -d NETLIST -i "$BUILD/sim" "$FINN/vivado/tb_finn_stream.sv" >>xvlog.txt
    xelab tb_finn_stream glbl -L unisims_ver -L secureip -debug typical -s snap >xelab.txt
  fi || { echo "error: $kind did not compile; see $dir"; exit 1; }
  echo "== $kind: simulate $(date +%T)"
  xsim snap -wdb waves.wdb -testplusarg "DIR=$BUILD/sim" -testplusarg FRAMES=1 \
    -tclbatch "$FINN/vivado/debug.tcl" | tee sim.txt
done
echo "== compare $(date +%T)"
python3 "$FINN/flow/compare_streams.py" "$BUILD/debug/rtl/streams.vcd" "$BUILD/debug/netlist/streams.vcd" |
  tee "$BUILD/debug/compare.txt"
