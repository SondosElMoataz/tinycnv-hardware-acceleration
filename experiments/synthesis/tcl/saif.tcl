# xsim batch script: record the activity of the netlist into the file named by the SAIF environment variable.
run 200 ns  ;# global set/reset
open_saif $::env(SAIF)
log_saif [get_objects -r /tb_array_slice/dut/*]
run all
close_saif
quit
