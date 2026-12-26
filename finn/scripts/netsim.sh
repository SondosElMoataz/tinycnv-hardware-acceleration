#!/usr/bin/env bash
# Simulate the routed netlist on golden images, record SAIF and report power. Runs in the container.
# Argument: file that defines BUILD, FINN, PERIOD_PS, WARMUP_NS, WINDOW_NS and FRAMES.
set -euo pipefail
set -a
source "$1"
SAIF=$BUILD/sim/activity.saif
set +a
cd "$BUILD/sim"
rm -f "$SAIF" "$BUILD/impl/power.rpt"
xvlog "$BUILD/impl/funcsim.v" "$XILINX_VIVADO/data/verilog/src/glbl.v"
xvlog -sv -d NETLIST -i "$BUILD/sim" "$FINN/vivado/tb_finn_stream.sv"
xelab tb_finn_stream glbl -L unisims_ver -L secureip -debug typical -s finn_netlist
xsim finn_netlist -testplusarg "DIR=$BUILD/sim" -testplusarg "FRAMES=$FRAMES" -testplusarg "PERIOD_PS=$PERIOD_PS" -tclbatch "$FINN/vivado/saif.tcl" | tee netsim.txt
grep -q '^DONE frames=' netsim.txt || { echo "error: the netlist simulation did not finish" >&2; exit 1; }
if grep -q '^ERROR' netsim.txt; then echo "error: the netlist outputs differ from the golden logits" >&2; exit 1; fi
vivado -mode batch -nojournal -log "$BUILD/impl/power.log" -source "$FINN/vivado/power.tcl" -tclargs "$BUILD/impl" "$SAIF"
