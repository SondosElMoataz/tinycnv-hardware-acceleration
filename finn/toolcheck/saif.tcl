open_saif counter.saif
log_saif [get_objects -r /tb_counter/dut/*]
run all
close_saif
quit
