# Post-route power with the SAIF of the netlist simulation.
#
#   vivado -mode batch -source finn/vivado/power.tcl -tclargs <impl_dir> <activity.saif>
lassign $argv out saif
open_checkpoint [file join $out post_route.dcp]
read_saif -strip_path tb_finn_stream/dut $saif
report_power -file [file join $out power.rpt]
