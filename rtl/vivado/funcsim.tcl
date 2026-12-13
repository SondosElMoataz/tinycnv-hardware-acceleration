# Write a functional simulation netlist of the routed design, so SAIF from
# simulating it matches the implemented net names.
#
#   vivado -mode batch -source rtl/vivado/funcsim.tcl -tclargs <impl_dir>
lassign $argv out
open_checkpoint [file join $out post_route.dcp]
write_verilog -mode funcsim -force [file join $out funcsim.v]
