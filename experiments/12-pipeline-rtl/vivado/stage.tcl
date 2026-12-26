# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "the wsl restarted what's current status" (the whole-design synthesis ran out of memory)
# Bottom-up flow for 16 GB machines (8 threads), one Vivado process per step (called by run.py pipeline_vivado):
#   synth <out_dir> <period_ns> <stage_module> <source> ...   one stage out of context -> <stage>.dcp and a stub
#   top   <out_dir> <period_ns> <top> <stage> ... -- <source> ...  top with the stages as black boxes, the stage
#                                                    checkpoints read in, then placement and routing
set_param general.maxThreads 8
set part xczu9eg-ffvb1156-2-e
set step [lindex $argv 0]
set out [lindex $argv 1]
set period [lindex $argv 2]
file mkdir $out
proc clock_xdc {out period} {
    set xdc [file join $out clock.xdc]
    set handle [open $xdc w]
    puts $handle "create_clock -name clk -period $period \[get_ports clk_i\]"
    close $handle
    read_xdc -mode out_of_context $xdc
}
if {$step eq "synth"} {
    set top [lindex $argv 3]
    read_verilog -sv [lrange $argv 4 end]
    clock_xdc $out $period
    synth_design -top $top -part $part -mode out_of_context
    write_checkpoint -force [file join $out $top.dcp]
    write_verilog -force -mode synth_stub [file join $out ${top}_stub.v]
    report_utilization -file [file join $out ${top}_utilization.rpt]
} else {
    set split [lsearch $argv --]
    set top [lindex $argv 3]
    set stages [lrange $argv 4 [expr {$split - 1}]]
    read_verilog -sv [lrange $argv [expr {$split + 1}] end]
    foreach stage $stages { read_verilog [file join $out ${stage}_stub.v] }
    clock_xdc $out $period
    synth_design -top $top -part $part -mode out_of_context
    foreach stage $stages {
        foreach cell [get_cells -hierarchical -filter "REF_NAME == $stage"] {
            read_checkpoint -cell $cell [file join $out $stage.dcp]
        }
    }
    opt_design
    place_design
    phys_opt_design
    route_design
    phys_opt_design
    write_checkpoint -force [file join $out post_route.dcp]
    report_timing_summary -file [file join $out timing_summary.rpt]
    report_timing -max_paths 10 -nworst 1 -path_type full -file [file join $out critical_paths.rpt]
    report_utilization -file [file join $out utilization.rpt]
    report_utilization -hierarchical -hierarchical_depth 2 -file [file join $out utilization_hierarchy.rpt]
    set routing_errors unknown
    regexp {# of nets with routing errors[ .]*:\s*(\d+)} [report_route_status -return_string] -> routing_errors
    set handle [open [file join $out facts.txt] w]
    puts $handle "vivado [version -short]"
    puts $handle "top $top"
    puts $handle "period_ns $period"
    puts $handle "wns_ns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1]]"
    puts $handle "whs_ns [get_property SLACK [get_timing_paths -delay_type min -max_paths 1 -nworst 1]]"
    puts $handle "routing_errors $routing_errors"
    foreach {key row} {lut "CLB LUTs" ff "CLB Registers" bram "Block RAM Tile" dsp "DSPs"} {
        regexp "\\|\\s*$row\\*?\\s*\\|\\s*(\[0-9.\]+)" [report_utilization -return_string] -> value
        puts $handle "$key $value"
    }
    close $handle
}
