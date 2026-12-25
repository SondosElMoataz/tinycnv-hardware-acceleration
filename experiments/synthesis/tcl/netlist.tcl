# Functional netlist of a routed experiment, for simulation with real activity.
#   vivado -mode batch -source netlist.tcl -tclargs <run_dir>
set out [lindex $argv 0]
open_checkpoint [file join $out post_route.dcp]
write_verilog -mode funcsim -force [file join $out funcsim.v]
