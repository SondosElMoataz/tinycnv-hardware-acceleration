# Post-route power of a routed experiment with recorded activity.
#   vivado -mode batch -source power.tcl -tclargs <run_dir> <activity.saif>
lassign $argv out saif
open_checkpoint [file join $out post_route.dcp]
read_saif -strip_path tb_array_slice/dut $saif
report_power -file [file join $out power.rpt]
report_power -hier all -hierarchical_depth 4 -file [file join $out power_hierarchy.rpt]
