# xsim: the bench stops after the results of images 2 and 4 are in memory; record the two intervals between, with loading, computation and
# write-back all active and the network already loaded.
run all
open_saif $::env(SAIF)
log_saif [get_objects -r /tb_accelerator_dma/dut/*]
run all
close_saif
run all
quit
