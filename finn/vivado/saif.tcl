# xsim batch script: record switching activity of the routed netlist in steady state.
#
# Environment: SAIF (output file), WARMUP_NS (skipped while the pipeline fills), WINDOW_NS (recorded;
# a whole number of initiation intervals, so the average covers complete images).
foreach name {SAIF WARMUP_NS WINDOW_NS} {
    if {![info exists ::env($name)]} { error "Set the $name environment variable" }
}
run $::env(WARMUP_NS) ns
open_saif $::env(SAIF)
log_saif [get_objects -r /tb_finn_stream/dut/*]
run $::env(WINDOW_NS) ns
close_saif
# Let the bench finish, so the outputs of the simulated images are checked too.
run all
quit
