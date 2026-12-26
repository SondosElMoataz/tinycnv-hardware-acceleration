# Out-of-context implementation of the accelerator on the project's chip.
#   vivado -mode batch -source implement.tcl -tclargs <out_dir> <period_ns> <full|synth> <source> ...
# Writes facts.txt ("name value" per line) and reports; `synth` stops after synthesis, for a quick look at the size.
set sources [lassign $argv out period stage]
set part xczu9eg-ffvb1156-2-e
file mkdir $out
if {[llength [get_parts -quiet $part]] == 0} { error "this Vivado installation has no support for $part" }
read_verilog -sv $sources
set xdc [file join $out clock.xdc]
set handle [open $xdc w]
puts $handle "create_clock -name clk -period $period \[get_ports clk_i\]"
close $handle
read_xdc -mode out_of_context $xdc
synth_design -top accelerator -part $part -mode out_of_context
# The layer number of the array changes at least six cycles before start_i, so the tables that it selects get four cycles.
set static [get_cells -hierarchical -quiet -regexp -filter {IS_SEQUENTIAL} {(.*/)?u_array/(mode|input_mode)_reg\[.*}]
if {[llength $static] == 0} { error "no layer registers found: the multicycle constraint would be lost" }
set_multicycle_path 4 -setup -from $static
set_multicycle_path 3 -hold -from $static
if {$stage eq "full"} {
    opt_design
    place_design
    phys_opt_design
    route_design
    phys_opt_design
    write_checkpoint -force [file join $out post_route.dcp]
}
report_timing_summary -file [file join $out timing_summary.rpt]
report_timing -max_paths 10 -nworst 1 -path_type full -file [file join $out critical_paths.rpt]
report_utilization -file [file join $out utilization.rpt]
report_utilization -hierarchical -hierarchical_depth 3 -file [file join $out utilization_hierarchy.rpt]
set routing_errors unknown
regexp {# of nets with routing errors[ .]*:\s*(\d+)} [report_route_status -return_string] -> routing_errors
set handle [open [file join $out facts.txt] w]
puts $handle "vivado [version -short]"
puts $handle "part $part"
puts $handle "stage $stage"
puts $handle "period_ns $period"
puts $handle "wns_ns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1]]"
puts $handle "whs_ns [get_property SLACK [get_timing_paths -delay_type min -max_paths 1 -nworst 1]]"
puts $handle "routing_errors $routing_errors"
close $handle
