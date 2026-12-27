# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes start new experiment with AXI DMA, FIFO ... make sure AXI DMA and fifo simulated as same as chip"
# Project flow of experiment 14 (called by run.py):
#   bd        <work> <clock_mhz> <burst> <in_depth> <out_depth> <reg_base> - --   block design only: build, validate, generate
#   sim       <work> <clock_mhz> <burst> <in_depth> <out_depth> <reg_base> <plusargs> -- <source> ...
#             xsim of tb_system: AMD IP simulation models, PS VIP, routed pipeline netlist
#   implement <work> <clock_mhz> <burst> <in_depth> <out_depth> <reg_base> <stage_dir> -- <source> ...
#             synthesis (pipeline stages from experiment 12's checkpoints), placement, routing, bitstream and system.xsa
set_param general.maxThreads 8
set split [lsearch $argv --]
lassign [lrange $argv 0 [expr {$split - 1}]] step work clock_mhz burst in_depth out_depth reg_base extra
set sources [lrange $argv [expr {$split + 1}] end]
set here [file dirname [info script]]

create_project -force system [file join $work project] -part xczu9eg-ffvb1156-2-e
set_property target_language Verilog [current_project]
source [file join $here memsys.tcl]
set bd [get_files memsys.bd]
generate_target all $bd
write_bd_tcl -force [file join $work memsys_bd.tcl]
foreach seg [get_bd_addr_segs -of_objects [get_bd_addr_spaces -of_objects [get_bd_cells *]]] {
    puts "address [get_property NAME $seg] [get_property OFFSET $seg] [get_property RANGE $seg]"
}
puts "pl_clk0_mhz [get_property CONFIG.PSU__CRL_APB__PL0_REF_CTRL__ACT_FREQMHZ [get_bd_cells zynq_ultra_ps_e_0]]"
if {$step eq "bd"} return

if {$step eq "sim"} {
    add_files -norecurse [lrange $sources 0 end-1]
    add_files -fileset sim_1 -norecurse [lindex $sources end]
    set_property file_type SystemVerilog [get_files *.sv]
    set_property -name xsim.elaborate.xelab.more_options -value {-L unisims_ver -L secureip} -objects [get_filesets sim_1]
    set_property top tb_system [get_filesets sim_1]
    set_property -name xsim.simulate.runtime -value all -objects [get_filesets sim_1]
    set_property -name xsim.simulate.xsim.more_options -value $extra -objects [get_filesets sim_1]
    set_property -name xsim.elaborate.mt_level -value 8 -objects [get_filesets sim_1]
    set_property -name xsim.elaborate.debug_level -value off -objects [get_filesets sim_1]
    # scripts only: run.py runs them after Vivado has exited (it held 1.3 GB that xelab needs)
    launch_simulation -simset sim_1 -mode behavioral -scripts_only
} else {
    # Experiment 12's stage checkpoints and stubs stand for the pipeline stages, as in its own top step
    foreach stage {stage_conv1 stage_conv2 stage_conv3 stage_fc} {
        add_files -norecurse [file join $extra ${stage}_stub.v] [file join $extra $stage.dcp]
    }
    add_files -norecurse $sources
    set_property file_type SystemVerilog [get_files *.sv]
    set_property top system_top [current_fileset]
    launch_runs synth_1 -jobs 4
    wait_on_run synth_1
    launch_runs impl_1 -to_step write_bitstream -jobs 4
    wait_on_run impl_1
    open_run impl_1
    write_checkpoint -force [file join $work post_route.dcp]
    write_hw_platform -fixed -include_bit -force [file join $work system.xsa]
    report_timing_summary -file [file join $work timing_summary.rpt]
    report_timing -max_paths 10 -nworst 1 -path_type full -file [file join $work critical_paths.rpt]
    report_utilization -file [file join $work utilization.rpt]
    report_utilization -hierarchical -hierarchical_depth 2 -file [file join $work utilization_hierarchy.rpt]
    report_power -file [file join $work power_vectorless.rpt]
    set routing_errors unknown
    regexp {# of nets with routing errors[ .]*:\s*(\d+)} [report_route_status -return_string] -> routing_errors
    set handle [open [file join $work facts.txt] w]
    puts $handle "vivado [version -short]"
    puts $handle "wns_ns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1]]"
    puts $handle "whs_ns [get_property SLACK [get_timing_paths -delay_type min -max_paths 1 -nworst 1]]"
    puts $handle "routing_errors $routing_errors"
    foreach {key row} {lut "CLB LUTs" ff "CLB Registers" bram "Block RAM Tile" dsp "DSPs"} {
        regexp "\\|\\s*$row\\*?\\s*\\|\\s*(\[0-9.\]+)" [report_utilization -return_string] -> value
        puts $handle "$key $value"
    }
    close $handle
}
