# Report post-route power with a SAIF from the funcsim netlist simulation.
#
#   vivado -mode batch -source rtl/vivado/power.tcl -tclargs <impl_dir> <activity.saif>
lassign $argv out saif
open_checkpoint [file join $out post_route.dcp]
read_saif -strip_path tb_tinycnv_top/dut $saif
report_power -file [file join $out power.rpt]

# Record which SAIF the power report used.
set handle [open [file join $out timing.txt] r]
set lines [split [string trimright [read $handle]] "\n"]
close $handle
set handle [open [file join $out timing.txt] w]
foreach line $lines {
    if {[string match "saif *" $line]} { set line "saif [file normalize $saif]" }
    puts $handle $line
}
close $handle
