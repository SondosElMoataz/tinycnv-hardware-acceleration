# Licence, device data and the implementation commands of the flow on an 8-bit counter.
set out [pwd]
set part $::env(FPGA_PART)
if {[llength [get_parts -quiet $part]] == 0} { error "Part $part is not installed" }
create_project -in_memory -part $part
read_verilog $::env(TOOLCHECK)/counter.v
synth_design -top counter -part $part -mode out_of_context
create_clock -name clk -period 10.0 [get_ports ap_clk]
opt_design
place_design
phys_opt_design
route_design
write_checkpoint -force $out/counter.dcp
write_verilog -mode funcsim -force $out/counter_funcsim.v
puts "WNS [get_property SLACK [get_timing_paths -max_paths 1]]"
