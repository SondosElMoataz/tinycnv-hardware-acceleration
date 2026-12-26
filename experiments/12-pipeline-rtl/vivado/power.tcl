# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes make changes" (SAIF power of experiment 12 from RTL simulation)
# Post-route power with recorded activity: -tclargs <routed checkpoint> <activity.saif> <out_dir> <strip_path>
lassign $argv dcp saif out strip
open_checkpoint $dcp
read_saif -strip_path $strip $saif
report_power -file [file join $out power.rpt]
report_power -hier all -hierarchical_depth 2 -file [file join $out power_hierarchy.rpt]
