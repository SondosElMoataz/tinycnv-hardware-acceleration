# The commands of FINN's own IP-generation script on a one-function design.
open_project hls_project
add_files $::env(TOOLCHECK)/hls_top.cpp -cflags "-std=c++14 -I$::env(FINN_ROOT)/deps/finn-hlslib"
set_top hls_top
open_solution sol1
set_part $::env(FPGA_PART)
create_clock -period 10.0 -name default
csynth_design
export_design -format ip_catalog
exit 0
