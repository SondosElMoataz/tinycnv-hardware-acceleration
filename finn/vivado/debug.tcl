# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "run one-frame solution can we run debugging mode like to
# invistgate or have more logs to investiage"
# Logs the streams between the FINN layers and the wires inside each MVAU block (its weight stream) to streams.vcd and
# the wave database, then runs. xsim keeps one VCD open, so the testbench's +DEBUG_VCD is not used here.
# Not recursive: a recursive get_objects on the netlist hangs xsim.
set top /tb_finn_stream/dut/finn_design_i
open_vcd streams.vcd
set scopes [list $top]
for {set i 0} {$i < 16} {incr i} { if {[llength [get_scopes -quiet $top/MVAU_rtl_$i]]} { lappend scopes $top/MVAU_rtl_$i } }
foreach scope $scopes {
    set objects [get_objects $scope/*]
    puts "debug.tcl: $scope [llength $objects] signals"
    log_vcd $objects
    log_wave $objects
}
run all
close_vcd
quit
