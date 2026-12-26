# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "let's think of DSPs, and LUTS how to distribute both on layers the best way ... yes do expr09 vivado is available"
# Out-of-context synthesis of one LUT compute block, DSPs forbidden. Called by synth.py.
#   vivado -mode batch -source synth.tcl -tclargs <top> <file.sv> <out_dir> <part> <period_ns>
lassign $argv top src out part period
read_verilog -sv $src
synth_design -top $top -part $part -mode out_of_context -max_dsp 0
create_clock -name clk -period $period [get_ports clk]
opt_design
report_utilization -file [file join $out utilization.rpt]
report_timing_summary -file [file join $out timing_summary.rpt]
set handle [open [file join $out wns.txt] w]
puts $handle [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
close $handle
