# One stage of the implementation of accelerator_dma in its own Vivado process, so that memory is released between stages.
#   vivado -mode batch -source stage.tcl -tclargs <work_dir> <period_ns> <synth|opt|place|route> <dma.xci> [<source> ...]
# Constraints and commands are those of rtl_v2/vivado/implement.tcl; the DMA is synthesized with the design.
set sources [lassign $argv out period stage dma]
set part xczu9eg-ffvb1156-2-e
file mkdir $out

proc layer_registers {} {
    return [get_cells -hierarchical -quiet -regexp -filter {IS_SEQUENTIAL} {(.*/)?u_array/(mode|input_mode)_reg\[.*}]
}
# A checkpoint that lost its constraints would be implemented without timing goals.
proc resume {file period} {
    open_checkpoint $file
    set clock [get_clocks -quiet clk]
    if {[llength $clock] != 1 || abs([get_property PERIOD $clock] - $period) > 0.001} { error "$file does not hold the $period ns clock" }
    set path [get_timing_paths -quiet -delay_type max -max_paths 1 -from [layer_registers]]
    if {[llength $path] == 0 || abs([get_property REQUIREMENT $path] - 4 * $period) > 0.01} { error "$file lost the multicycle constraint of the layer registers" }
}
proc reports {dir stage period part} {
    file mkdir $dir
    report_timing_summary -file [file join $dir timing_summary.rpt]
    report_timing -max_paths 10 -nworst 1 -path_type full -file [file join $dir critical_paths.rpt]
    report_utilization -file [file join $dir utilization.rpt]
    report_utilization -hierarchical -hierarchical_depth 3 -file [file join $dir utilization_hierarchy.rpt]
    set routing_errors unknown
    regexp {# of nets with routing errors[ .]*:\s*(\d+)} [report_route_status -return_string] -> routing_errors
    set handle [open [file join $dir facts.txt] w]
    foreach {name value} [list vivado [version -short] part $part stage $stage period_ns $period \
        wns_ns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1]] \
        whs_ns [get_property SLACK [get_timing_paths -delay_type min -max_paths 1 -nworst 1]] routing_errors $routing_errors] { puts $handle "$name $value" }
    close $handle
}

switch $stage {
    synth {
        create_project -in_memory -part $part
        read_ip $dma
        set_property generate_synth_checkpoint false [get_files $dma]
        generate_target synthesis [get_ips]
        read_verilog -sv $sources
        set xdc [file join $out clock.xdc]
        set handle [open $xdc w]
        puts $handle "create_clock -name clk -period $period \[get_ports clk_i\]"
        close $handle
        read_xdc -mode out_of_context $xdc
        synth_design -top accelerator_dma -part $part -mode out_of_context
        set static [layer_registers]
        if {[llength $static] == 0} { error "no layer registers found: the multicycle constraint would be lost" }
        set_multicycle_path 4 -setup -from $static
        set_multicycle_path 3 -hold -from $static
        reports [file join $out reports_size] synth $period $part
        write_checkpoint -force [file join $out post_synth.dcp]
    }
    opt   { resume [file join $out post_synth.dcp] $period; opt_design; write_checkpoint -force [file join $out post_opt.dcp] }
    place { resume [file join $out post_opt.dcp] $period; place_design; phys_opt_design; write_checkpoint -force [file join $out post_place.dcp] }
    route {
        resume [file join $out post_place.dcp] $period
        route_design
        phys_opt_design
        reports [file join $out reports_full] full $period $part
        write_checkpoint -force [file join $out post_route.dcp]
    }
    default { error "unknown stage $stage" }
}
