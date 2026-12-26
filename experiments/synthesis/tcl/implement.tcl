# Out-of-context implementation of one experiment module, with checks of what Vivado really built.
#
#   vivado -mode batch -source implement.tcl -tclargs <out_dir> <top> <period_ns> <NAME=value> ...
#
# Writes facts.txt (one "name value" per line), utilization and timing reports, and post_route.dcp.
if {[llength $argv] < 3} { error "usage: -tclargs <out_dir> <top> <period_ns> \[NAME=value ...\]" }
set out [lindex $argv 0]
set top [lindex $argv 1]
set period [lindex $argv 2]
set generics [lrange $argv 3 end]
set part xczu9eg-ffvb1156-2-e
set root [file dirname [file dirname [file normalize [info script]]]]
file mkdir $out

# GENERATED=<dir> selects the shared array: the plan package comes first, then its users.
if {[string match GENERATED=* [lindex $generics 0]]} {
    set generated [string range [lindex $generics 0] 10 end]
    set generics [lrange $generics 1 end]
    set sources [concat $generated/plan_pkg.sv $root/rtl/accumulator.sv $root/rtl/sum_tree.sv $root/rtl/pe_group.sv $generated/routes.sv \
        [lsort [glob $root/shared/rtl/*.sv]]]
} else {
    set sources [lsort [glob $root/rtl/*.sv]]
}
read_verilog -sv $sources
set xdc [file join $out clock.xdc]
set handle [open $xdc w]
puts $handle "create_clock -name clk -period $period \[get_ports clk_i\]"
close $handle
read_xdc -mode out_of_context $xdc

set generic_args {}
foreach g $generics { lappend generic_args -generic $g }
synth_design -top $top -part $part -mode out_of_context {*}$generic_args
if {$top eq "shared_array"} {
    # The layer number and the tables it selects change at least six cycles before start_i, so they get four cycles.
    set static [get_cells -hierarchical -quiet -regexp -filter {IS_SEQUENTIAL} {(.*/)?(mode|hold|input_mode)_reg\[.*}]
    if {[llength $static] == 0} { error "no mode registers found: the multicycle constraint would be lost" }
    set_multicycle_path 4 -setup -from $static
    set_multicycle_path 3 -hold -from $static
}
opt_design
place_design
phys_opt_design
route_design
write_checkpoint -force [file join $out post_route.dcp]
report_timing_summary -file [file join $out timing_summary.rpt]
report_timing -max_paths 5 -nworst 1 -path_type full -file [file join $out critical_paths.rpt]
report_utilization -file [file join $out utilization.rpt]
report_utilization -hierarchical -hierarchical_depth 4 -file [file join $out utilization_hierarchy.rpt]

# Did Vivado infer the DSPs, their registers and the cascade that the RTL describes?
set dsps [get_cells -hierarchical -quiet -filter {REF_NAME == DSP48E2}]
set chained 0
set pipelined 0
set preadder 0
foreach dsp $dsps {
    # A DSP continues a chain when its cascade input is driven by another DSP, not tied to ground.
    set nets [get_nets -quiet -of_objects [get_pins -quiet -of_objects $dsp -filter {REF_PIN_NAME =~ PCIN*}]]
    if {[llength $nets] > 0} {
        set drivers [get_cells -quiet -of_objects [get_pins -quiet -leaf -of_objects $nets -filter {DIRECTION == OUT}]]
        if {[llength $drivers] > 0 && [string match DSP* [get_property REF_NAME [lindex $drivers 0]]]} { incr chained }
    }
    if {[get_property MREG $dsp] == 1 && [get_property PREG $dsp] == 1} { incr pipelined }
    if {[get_property ADREG $dsp] == 1 && [get_property AMULTSEL $dsp] eq "AD"} { incr preadder }
}

proc used {report label} {
    # First number after a row label of report_utilization, e.g. "| CLB LUTs* | 10679 | ..."
    foreach line [split $report "\n"] {
        if {[regexp "^\\|\\s*$label\\*?\\s*\\|\\s*(\[0-9.\]+)" $line -> value]} { return $value }
    }
    return 0
}
set report [report_utilization -return_string]
set worst [get_timing_paths -delay_type max -max_paths 1 -nworst 1]
set hold [get_timing_paths -delay_type min -max_paths 1 -nworst 1]
set handle [open [file join $out facts.txt] w]
puts $handle "vivado [version -short]"
puts $handle "period_ns $period"
puts $handle "wns_ns [get_property SLACK $worst]"
puts $handle "whs_ns [get_property SLACK $hold]"
puts $handle "lut [used $report {CLB LUTs}]"
puts $handle "lut_memory [used $report {LUT as Memory}]"
puts $handle "ff [used $report {CLB Registers}]"
puts $handle "carry [used $report {CARRY8}]"
puts $handle "bram36 [used $report {Block RAM Tile}]"
puts $handle "dsp [llength $dsps]"
puts $handle "dsp_chained $chained"
puts $handle "dsp_pipelined $pipelined"
puts $handle "dsp_preadder $preadder"
set routing_errors unknown
regexp {# of nets with routing errors[ .]*:\s*(\d+)} [report_route_status -return_string] -> routing_errors
puts $handle "routing_errors $routing_errors"
close $handle
