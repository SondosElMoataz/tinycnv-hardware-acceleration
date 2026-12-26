# Functional netlist of the routed design, for simulation with real activity: -tclargs <run_dir>
set out [lindex $argv 0]
open_checkpoint [file join $out post_route.dcp]
write_verilog -mode funcsim -force [file join $out funcsim.v]
