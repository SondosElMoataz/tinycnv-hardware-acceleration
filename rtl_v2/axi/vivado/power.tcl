# Post-route power with recorded activity: -tclargs <run_dir> <activity.saif>
lassign $argv out saif
open_checkpoint [file join $out post_route.dcp]
read_saif -strip_path tb_accelerator_dma/dut $saif
report_power -file [file join $out reports_full power.rpt]
report_power -hier all -hierarchical_depth 4 -file [file join $out reports_full power_hierarchy.rpt]
