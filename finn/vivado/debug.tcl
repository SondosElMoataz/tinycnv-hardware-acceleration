# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "run one-frame solution can we run debugging mode like to
# invistgate or have more logs to investiage"
# Logs the signals of one hierarchy level (the streams between the FINN layers) to the wave database, then runs.
# Not recursive: a recursive get_objects on the netlist hangs xsim.
log_wave [get_objects /tb_finn_stream/dut/finn_design_i/*]
run all
quit
