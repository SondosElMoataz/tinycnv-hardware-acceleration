# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "continue with expr 12 with power"
# Functional netlist of the routed design, for the SAIF simulation: -tclargs <routed checkpoint> <netlist.v>
lassign $argv dcp netlist
open_checkpoint $dcp
write_verilog -mode funcsim -force $netlist
