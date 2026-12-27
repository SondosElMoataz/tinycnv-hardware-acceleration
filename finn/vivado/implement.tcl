# Out-of-context implementation of a FINN stitched IP, with the recipe of rtl/vivado/implement.tcl.
#
#   vivado -mode batch -source finn/vivado/implement.tcl -tclargs <stitched_ip_dir> <out_dir> <period_ns>
#
# Each call runs one stage (synthesis, placement, routing, reports), saves a checkpoint and exits, which releases
# its memory; finn/scripts/implement.sh repeats it. Delete <out_dir> to start over.
#
# When the routed design misses the target period, the reports stage signs it off at the shortest period it meets
# (rounded up to 0.01 ns). Placement and routing are unchanged; timing.txt holds both periods.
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

proc functional_failure {message} {
    puts "FUNCTIONAL FAILURE: $message"
    error $message
}

# Weight memories of the stitched IP: layer, words, width and initial values, from the generated wrappers.
proc weight_memories {stitched} {
    set memories {}
    foreach path [lsort [glob -directory $stitched ip/verilog/rtl_ops/*/*_memstream_wrapper.v]] {
        set handle [open $path]
        set text [read $handle]
        close $handle
        foreach name {SETS DEPTH WIDTH} {
            if {![regexp "parameter\\s+$name\\s*=\\s*(\\d+)" $text -> $name]} { error "No $name in $path" }
        }
        if {![regexp {parameter\s+INIT_FILE\s*=\s*"([^"]+)"} $text -> init]} { error "No INIT_FILE in $path" }
        lappend memories [list [regsub {_memstream_wrapper\.v$} [file tail $path] {}] [expr {$SETS * $DEPTH}] $WIDTH $init]
    }
    return $memories
}

# Vivado 2026.2 builds a weight memory of a single word from registers and drops the values of $readmemh, although
# it reports the file as read. opt_design would then replace the weights with zeros. Set the initial value of every
# register from the weight file and read it back. Deeper memories keep their values as RAM; any in registers is an error.
# Returns {layer bits} for each repaired memory, bit 0 first, and records the checks in weights.txt.
proc restore_weights {stitched out} {
    set repaired {}
    set log [open [file join $out weights.txt] w]
    foreach memory [weight_memories $stitched] {
        lassign $memory layer words width init
        set prefix "*/${layer}_wstrm/*blkMem.Mem_reg*"
        set registers [get_cells -quiet -hierarchical -filter "IS_PRIMITIVE && REF_NAME =~ FD* && NAME =~ $prefix"]
        if {$words > 1} {
            if {[llength $registers]} { functional_failure "$layer: $words weight words in registers; their initial values are not checked" }
            puts $log "$layer words=$words width=$width memory=RAM"
            continue
        }
        if {[llength $registers] != $width} { functional_failure "$layer: [llength $registers] weight registers, expected $width" }
        set handle [open $init]
        set word [string trim [read $handle]]
        close $handle
        if {![regexp {^[0-9a-fA-F]+$} $word] || [string length $word] * 4 > $width} { functional_failure "$layer: $init is not one word of $width bits" }
        set bits {}
        foreach digit [lreverse [split $word {}]] {
            scan $digit %x value
            for {set i 0} {$i < 4} {incr i} { lappend bits [expr {($value >> $i) & 1}] }
        }
        while {[llength $bits] < $width} { lappend bits 0 }
        array unset cells
        foreach cell $registers {
            if {![regexp {\[(\d+)\]$} $cell -> bit]} { functional_failure "$layer: unexpected register $cell" }
            set cells($bit) $cell
        }
        set lost 0
        for {set bit 0} {$bit < $width} {incr bit} {
            if {![info exists cells($bit)]} { functional_failure "$layer: no register for weight bit $bit" }
            set want "1'b[lindex $bits $bit]"
            if {[get_property INIT $cells($bit)] ne $want} {
                incr lost
                set_property INIT $want $cells($bit)
            }
            if {[get_property INIT $cells($bit)] ne $want} { functional_failure "$layer: weight bit $bit was not restored" }
        }
        puts $log "$layer words=1 width=$width memory=registers ones=[expr [join $bits +]] restored=$lost init=$init"
        lappend repaired [list $layer $bits]
    }
    close $log
    puts "Weight memories checked; registers restored in: [lmap r $repaired {lindex $r 0}]"
    return $repaired
}

# After optimization no weight bit of value 1 may be tied to ground.
proc check_weights {repaired out} {
    set log [open [file join $out weights.txt] a]
    foreach item $repaired {
        lassign $item layer bits
        set checked 0
        for {set bit 0} {$bit < [llength $bits]} {incr bit} {
            if {![lindex $bits $bit]} { continue }
            set net [get_nets -quiet -of_objects [get_pins -quiet -hierarchical -filter "NAME =~ */${layer}_wstrm/m_axis_0_tdata\[$bit\]"]]
            if {![llength $net]} { functional_failure "$layer: weight output $bit is not connected after optimization" }
            if {[get_property TYPE [lindex $net 0]] eq "GROUND"} { functional_failure "$layer: weight bit $bit was optimized to zero" }
            incr checked
        }
        puts $log "$layer after_optimization ones_checked=$checked grounded=0"
    }
    close $log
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

# A routed design may already carry its longer sign-off period, if the reports stage was interrupted.
if {[llength [get_clocks -quiet]] != 1 || ([get_property PERIOD [get_clocks]] != $period
    && !($resume eq "post_route" && [get_property PERIOD [get_clocks]] > $period))} {
    error "Expected exactly one clock of $period ns, found: [get_clocks -quiet]"
}
if {$resume eq "post_synth"} {
    stage placement
    set repaired [restore_weights $stitched $out]
    opt_design
    check_weights $repaired $out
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
set signoff [get_property PERIOD [get_clocks]]
set slack [get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1]]
if {$slack < 0} {
    set signoff [expr {ceil(($signoff - $slack) * 100 - 1e-6) / 100}]
    puts "Target of $period ns missed by [expr {-$slack}] ns; signing off at $signoff ns"
    create_clock -name clk -period $signoff [get_ports ap_clk]
    file copy -force [file join $out post_route.dcp] [file join $out post_route_target.dcp]
    save $out post_route
}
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
puts $handle "target_period_ns $period"
puts $handle "period_ns $signoff"
puts $handle "wns_ns [get_property SLACK $worst]"
puts $handle "whs_ns [get_property SLACK $hold]"
close $handle
stage done
