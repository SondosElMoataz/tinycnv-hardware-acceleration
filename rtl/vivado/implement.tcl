# Out-of-context Vivado implementation of tinycnv_top with post-route reports.
#
#   vivado -mode batch -source rtl/vivado/implement.tcl \
#       -tclargs <out_dir> <period_ns> <zero_gating 0|1> [activity.saif]
#
# Run from the repository root. Without a SAIF file, report_power uses default
# vectorless activity, which the comparison matrix does not accept.
if {[llength $argv] < 3} {
    error "usage: -tclargs <out_dir> <period_ns> <zero_gating> \[activity.saif\]"
}
lassign $argv out period gating saif
set part xczu9eg-ffvb1156-2-e
file mkdir $out

set handle [open rtl/files.f r]
foreach source [split [string trim [read $handle]] "\n"] {
    if {[string trim $source] ne ""} { read_verilog -sv [string trim $source] }
}
close $handle

# Only register-to-register paths are constrained: out of context, the
# accelerator has no board I/O timing.
set xdc [file join $out clock.xdc]
set handle [open $xdc w]
puts $handle "create_clock -name clk -period $period \[get_ports clk_i\]"
close $handle
read_xdc -mode out_of_context $xdc

synth_design -top tinycnv_top -part $part -mode out_of_context -generic ZERO_GATING=$gating
opt_design
place_design
phys_opt_design
route_design
write_checkpoint -force [file join $out post_route.dcp]

report_timing_summary -file [file join $out timing_summary.rpt]
report_utilization -file [file join $out utilization.rpt]
if {$saif ne ""} {
    # The SAIF hierarchy starts at the testbench; strip it to match design names.
    read_saif -strip_path tb_tinycnv_top/dut $saif
}
report_power -file [file join $out power.rpt]

set worst [get_timing_paths -delay_type max -max_paths 1 -nworst 1]
set handle [open [file join $out timing.txt] w]
puts $handle "vivado_version [version -short]"
puts $handle "part $part"
puts $handle "zero_gating $gating"
puts $handle "period_ns $period"
puts $handle "wns_ns [get_property SLACK $worst]"
puts $handle "saif [expr {$saif eq "" ? "none" : [file normalize $saif]}]"
close $handle
