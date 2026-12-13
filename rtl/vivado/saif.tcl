# xsim batch script: record switching activity of the accelerator into a SAIF
# file while tb_tinycnv_top runs real CIFAR-10 images. Pass the output path
# through the SAIF environment variable (default build/rtl/activity.saif).
set saif [expr {[info exists ::env(SAIF)] ? $::env(SAIF) : "build/rtl/activity.saif"}]
open_saif $saif
# With -generic_top the top scope is named "\tb_tinycnv_top(ZERO_GATING=...) ".
set top [lsearch -inline [get_scopes /*] "*tb_tinycnv_top*"]
log_saif [get_objects -r $top/dut/*]
run all
close_saif
quit
