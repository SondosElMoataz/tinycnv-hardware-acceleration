# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "start building RTL for best combination setup from results 10, 9, 8 ... yes do it and run vivado on it after you run testbench"
# Out-of-context synthesis, placement and routing of one block on the XCZU9EG (flow of rtl_v2/vivado/implement.tcl).
#   vivado -mode batch -source implement.tcl -tclargs <out_dir> <period_ns> <top> <source> ...
set sources [lassign $argv out period top]
set part xczu9eg-ffvb1156-2-e
file mkdir $out
read_verilog -sv $sources
set xdc [file join $out clock.xdc]
set handle [open $xdc w]
puts $handle "create_clock -name clk -period $period \[get_ports clk_i\]"
close $handle
read_xdc -mode out_of_context $xdc
synth_design -top $top -part $part -mode out_of_context
opt_design
place_design
phys_opt_design
route_design
phys_opt_design
write_checkpoint -force [file join $out post_route.dcp]
report_timing_summary -file [file join $out timing_summary.rpt]
report_timing -max_paths 10 -nworst 1 -path_type full -file [file join $out critical_paths.rpt]
report_utilization -file [file join $out utilization.rpt]
set routing_errors unknown
regexp {# of nets with routing errors[ .]*:\s*(\d+)} [report_route_status -return_string] -> routing_errors
set handle [open [file join $out facts.txt] w]
puts $handle "vivado [version -short]"
puts $handle "top $top"
puts $handle "period_ns $period"
puts $handle "wns_ns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1]]"
puts $handle "whs_ns [get_property SLACK [get_timing_paths -delay_type min -max_paths 1 -nworst 1]]"
puts $handle "routing_errors $routing_errors"
foreach {key row} {lut "CLB LUTs" ff "CLB Registers" dsp "DSPs"} {
    regexp "\\|\\s*$row\\*?\\s*\\|\\s*(\\d+)" [report_utilization -return_string] -> value
    puts $handle "$key $value"
}
close $handle
