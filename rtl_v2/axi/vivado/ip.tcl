# The AXI DMA of accelerator_dma: simple mode, 64-bit memory ports, transfers of up to 64 MB. Write bursts hold one result, so none waits for the next image. -tclargs <directory>
file mkdir [lindex $argv 0]
create_project -in_memory -part xczu9eg-ffvb1156-2-e
create_ip -name axi_dma -vendor xilinx.com -library ip -module_name axi_dma_0 -dir [lindex $argv 0]
set_property -dict {CONFIG.c_include_sg 0 CONFIG.c_sg_include_stscntrl_strm 0 CONFIG.c_sg_length_width 26 CONFIG.c_m_axi_mm2s_data_width 64
    CONFIG.c_m_axis_mm2s_tdata_width 64 CONFIG.c_mm2s_burst_size 64 CONFIG.c_m_axi_s2mm_data_width 64 CONFIG.c_s2mm_burst_size 4
    CONFIG.c_include_mm2s_dre 0 CONFIG.c_include_s2mm_dre 0} [get_ips axi_dma_0]
generate_target all [get_ips axi_dma_0]
