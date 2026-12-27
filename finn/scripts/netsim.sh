#!/usr/bin/env bash
# Simulate the routed netlist on golden images, record SAIF and report power. Runs in the container.
# Argument: file that defines BUILD, FINN, PERIOD_PS, DUMP_AFTER, DUMP_CYCLES and FRAMES.
#
# Activity is recorded as VCD and converted. XSim's log_saif needs "get_objects -r", whose time grows with about the
# square of the number of nets (17 min for v2_resources, 1 h 51 min for v2_throughput_optimized).
set -euo pipefail
set -a
source "$1"
SAIF=$BUILD/sim/activity.saif
set +a
cd "$BUILD/sim"
rm -f "$SAIF" activity.vcd "$BUILD/impl/power.rpt"
xvlog "$BUILD/impl/funcsim.v" "$XILINX_VIVADO/data/verilog/src/glbl.v"
xvlog -sv -d NETLIST -i "$BUILD/sim" "$FINN/vivado/tb_finn_stream.sv"
xelab tb_finn_stream glbl -L unisims_ver -L secureip -debug typical -s finn_netlist
xsim finn_netlist -testplusarg "DIR=$BUILD/sim" -testplusarg "FRAMES=$FRAMES" -testplusarg "PERIOD_PS=$PERIOD_PS" \
  -testplusarg "DUMP_AFTER=$DUMP_AFTER" -testplusarg "DUMP_CYCLES=$DUMP_CYCLES" -runall | tee netsim.txt
if grep -q '^ERROR' netsim.txt; then echo "FUNCTIONAL FAILURE: the netlist outputs differ from the golden logits" >&2; exit 1; fi
grep -q '^DONE frames=' netsim.txt || { echo "error: the netlist simulation did not finish" >&2; exit 1; }
grep -q '^DUMP ends' netsim.txt || { echo "error: the activity window is incomplete" >&2; exit 1; }
python3 "$FINN/flow/vcd2saif.py" activity.vcd "$SAIF" "$BUILD/impl/funcsim.v" finn_design_wrapper
vivado -mode batch -nojournal -log "$BUILD/impl/power.log" -source "$FINN/vivado/power.tcl" -tclargs "$BUILD/impl" "$SAIF"
matched=$(grep -oP 'Design Nets Matched\s*\|\s*\K[0-9]+' "$BUILD/impl/power.rpt" || echo 0)
echo "Nets with recorded activity: $matched%"
((matched >= 95)) || { mv "$BUILD/impl/power.rpt" "$BUILD/impl/power_low_coverage.rpt"; echo "error: activity covers only $matched% of the nets" >&2; exit 1; }
rm -f activity.vcd
