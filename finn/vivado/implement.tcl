# Out-of-context implementation of a FINN stitched IP, with the recipe of rtl/vivado/implement.tcl.
#
#   vivado -mode batch -source finn/vivado/implement.tcl -tclargs <stitched_ip_dir> <out_dir> <period_ns>
#
# Each call runs one stage (synthesis, placement, routing, reports), saves a checkpoint and exits, which releases
# its memory; finn/scripts/implement.sh repeats it. Delete <out_dir> to start over.
if {[llength $argv] != 3} { error "usage: -tclargs <stitched_ip_dir> <out_dir> <period_ns>" }
lassign $argv stitched out period
set part xczu9eg-ffvb1156-2-e
set top finn_design_wrapper
file mkdir $out
set out [file normalize $out]
set stitched [file normalize $stitched]

proc stage {name} { puts "STAGE $name [clock format [clock seconds] -format %H:%M:%S]" }

# Write under a temporary name first, so an interrupted write never looks complete.
proc save {out name} {
    write_checkpoint -force [file join $out partial.dcp]
    file rename -force [file join $out partial.dcp] [file join $out $name.dcp]
}

set stages {post_route post_place post_synth}
set resume none
foreach name $stages {
    if {[file exists [file join $out $name.dcp]]} { set resume $name; break }
}
puts "Resuming from: $resume"

if {$resume eq "none"} {
    stage synthesis
    set xdc [file join $out clock.xdc]
    set handle [open $xdc w]
    puts $handle "create_clock -name clk -period $period \[get_ports ap_clk\]"
    close $handle

    open_project [file join $stitched finn_vivado_stitch_proj.xpr]
    if {[get_property PART [current_project]] ne $part} { error "The stitched IP targets another part" }
    if {[llength [get_files -quiet $xdc]] == 0} { add_files -fileset constrs_1 $xdc }
    set_property top $top [current_fileset]
    set_property -name {STEPS.SYNTH_DESIGN.ARGS.MORE OPTIONS} -value {-mode out_of_context} -objects [get_runs synth_1]
    # The weight memories are synthesized again: finn/patches/memstream-one-word.patch changes memstream.sv, and
    # their cached runs would keep a one-word memory without its weights.
    foreach run [get_runs -quiet *wstrm*_synth_1] { reset_run $run }
    reset_run synth_1
    launch_runs synth_1 -jobs 1
    wait_on_run synth_1
    if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} { error "Synthesis failed" }
    open_run synth_1
    save $out post_synth
    exit
} else {
    open_checkpoint [file join $out $resume.dcp]
}

if {[llength [get_clocks -quiet]] != 1 || [get_property PERIOD [get_clocks]] != $period} {
    error "Expected exactly one clock of $period ns, found: [get_clocks -quiet]"
}
if {$resume eq "post_synth"} {
    stage placement
    opt_design
    place_design
    phys_opt_design
    save $out post_place
    exit
}
if {$resume eq "post_place"} {
    stage routing
    route_design
    save $out post_route
    exit
}

stage reports
report_timing_summary -file [file join $out timing_summary.rpt]
report_utilization -file [file join $out utilization.rpt]
report_utilization -hierarchical -hierarchical_depth 3 -file [file join $out utilization_hierarchical.rpt]
report_route_status -file [file join $out route_status.rpt]
write_verilog -mode funcsim -force [file join $out funcsim.v]

set worst [get_timing_paths -delay_type max -max_paths 1 -nworst 1]
set hold [get_timing_paths -delay_type min -max_paths 1 -nworst 1]
set handle [open [file join $out timing.txt] w]
puts $handle "vivado_version [version -short]"
puts $handle "part $part"
puts $handle "period_ns $period"
puts $handle "wns_ns [get_property SLACK $worst]"
puts $handle "whs_ns [get_property SLACK $hold]"
close $handle
stage done
