# xsim: the bench stops after the first image; record the following images, so that loading the weights is not part of the power.
run all
open_saif $::env(SAIF)
log_saif [get_objects -r /tb_accelerator/dut/*]
run all
close_saif
quit
