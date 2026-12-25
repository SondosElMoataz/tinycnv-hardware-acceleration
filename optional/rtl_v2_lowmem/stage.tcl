# One stage of the out-of-context implementation in its own Vivado process, so that memory is released between stages.
#   vivado -mode batch -source stage.tcl -tclargs <work_dir> <period_ns> <synth|opt|place|route> <threads> [<source> ...]
# Commands, constraints and options are those of rtl_v2/vivado/implement.tcl; only the checkpoints between them are added.
set sources [lassign $argv out period stage threads]
set part xczu9eg-ffvb1156-2-e
set_param general.maxThreads $threads

proc layer_registers {} {
    return [get_cells -hierarchical -quiet -regexp -filter {IS_SEQUENTIAL} {(.*/)?u_array/(mode|input_mode)_reg\[.*}]
}

# A checkpoint that lost its constraints would be implemented without timing goals.
proc resume {file period} {
    open_checkpoint $file
    set clock [get_clocks -quiet clk]
    if {[llength $clock] != 1 || abs([get_property PERIOD $clock] - $period) > 0.001} { error "$file does not hold the $period ns clock" }
    set static [layer_registers]
    set path {}
    if {[llength $static]} { set path [get_timing_paths -quiet -delay_type max -max_paths 1 -from $static] }
    if {[llength $path] == 0} {
        puts "WARNING: the multicycle constraint of the layer registers could not be checked"
    } elseif {abs([get_property REQUIREMENT $path] - 4 * $period) > 0.01} {
        error "$file lost the multicycle constraint of the layer registers"
    }
}

# The checkpoint gets its final name only when it is complete.
proc save {out name} {
    write_checkpoint -force [file join $out partial.dcp]
    file rename -force [file join $out partial.dcp] [file join $out $name.dcp]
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
    puts $handle "vivado [version -short]"
    puts $handle "part $part"
    puts $handle "stage $stage"
    puts $handle "period_ns $period"
    puts $handle "wns_ns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1]]"
    puts $handle "whs_ns [get_property SLACK [get_timing_paths -delay_type min -max_paths 1 -nworst 1]]"
    puts $handle "routing_errors $routing_errors"
    close $handle
}

switch $stage {
    synth {
        if {[llength [get_parts -quiet $part]] == 0} { error "this Vivado installation has no support for $part" }
        read_verilog -sv $sources
        set xdc [file join $out clock.xdc]
        set handle [open $xdc w]
        puts $handle "create_clock -name clk -period $period \[get_ports clk_i\]"
        close $handle
        read_xdc -mode out_of_context $xdc
        synth_design -top accelerator -part $part -mode out_of_context
        set static [layer_registers]
        if {[llength $static] == 0} { error "no layer registers found: the multicycle constraint would be lost" }
        set_multicycle_path 4 -setup -from $static
        set_multicycle_path 3 -hold -from $static
        reports [file join $out reports_size] synth $period $part
        save $out post_synth
    }
    opt {
        resume [file join $out post_synth.dcp] $period
        opt_design
        save $out post_opt
    }
    place {
        resume [file join $out post_opt.dcp] $period
        place_design
        phys_opt_design
        save $out post_place
    }
    route {
        resume [file join $out post_place.dcp] $period
        route_design
        phys_opt_design
        reports [file join $out reports_full] full $period $part
        save $out post_route
    }
    default { error "unknown stage $stage" }
}
