# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes start new experiment with AXI DMA, FIFO ... make sure AXI DMA and fifo simulated as same as chip"
# Block design memsys (AMD IP only): Zynq UltraScale+ PS with HP0 (128 bit) and HPM0, AXI DMA (no scatter-gather),
# two AXIS data FIFOs, two SmartConnects, processor system reset. Sourced by system.tcl after
#   set clock_mhz, burst, in_depth, out_depth, reg_base
create_bd_design memsys

set ps [create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e zynq_ultra_ps_e_0]
set_property -dict [list CONFIG.PSU__USE__M_AXI_GP0 1 CONFIG.PSU__USE__M_AXI_GP1 0 CONFIG.PSU__USE__M_AXI_GP2 0 \
    CONFIG.PSU__USE__S_AXI_GP2 1 CONFIG.PSU__SAXIGP2__DATA_WIDTH 128 \
    CONFIG.PSU__FPGA_PL0_ENABLE 1 CONFIG.PSU__CRL_APB__PL0_REF_CTRL__SRCSEL IOPLL \
    CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ $clock_mhz] $ps

set dma [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_dma axi_dma_0]
set_property -dict [list CONFIG.c_include_sg 0 CONFIG.c_sg_length_width 26 CONFIG.c_addr_width 32 \
    CONFIG.c_m_axi_mm2s_data_width 128 CONFIG.c_m_axis_mm2s_tdata_width 128 CONFIG.c_mm2s_burst_size $burst \
    CONFIG.c_m_axi_s2mm_data_width 128 CONFIG.c_s_axis_s2mm_tdata_width 128 CONFIG.c_s2mm_burst_size $burst] $dma

set fin [create_bd_cell -type ip -vlnv xilinx.com:ip:axis_data_fifo fifo_in]
set_property -dict [list CONFIG.TDATA_NUM_BYTES 16 CONFIG.FIFO_DEPTH $in_depth CONFIG.HAS_TLAST 1 CONFIG.HAS_RD_DATA_COUNT 1] $fin
set fout [create_bd_cell -type ip -vlnv xilinx.com:ip:axis_data_fifo fifo_out]
set_property -dict [list CONFIG.TDATA_NUM_BYTES 16 CONFIG.FIFO_DEPTH $out_depth CONFIG.HAS_TLAST 1 CONFIG.HAS_TKEEP 1] $fout

set sc_hp [create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect sc_hp]
set_property -dict [list CONFIG.NUM_SI 2 CONFIG.NUM_MI 1] $sc_hp
set sc_ctl [create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect sc_ctl]
set_property -dict [list CONFIG.NUM_SI 1 CONFIG.NUM_MI 1] $sc_ctl
set rst [create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset rst_0]

# Data: DDR -> HP0 -> DMA MM2S -> fifo_in -> M_AXIS_IN (framer); S_AXIS_OUT -> fifo_out -> DMA S2MM -> HP0 -> DDR
connect_bd_intf_net [get_bd_intf_pins axi_dma_0/M_AXI_MM2S] [get_bd_intf_pins sc_hp/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins axi_dma_0/M_AXI_S2MM] [get_bd_intf_pins sc_hp/S01_AXI]
connect_bd_intf_net [get_bd_intf_pins sc_hp/M00_AXI] [get_bd_intf_pins zynq_ultra_ps_e_0/S_AXI_HP0_FPD]
connect_bd_intf_net [get_bd_intf_pins zynq_ultra_ps_e_0/M_AXI_HPM0_FPD] [get_bd_intf_pins sc_ctl/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins sc_ctl/M00_AXI] [get_bd_intf_pins axi_dma_0/S_AXI_LITE]
connect_bd_intf_net [get_bd_intf_pins axi_dma_0/M_AXIS_MM2S] [get_bd_intf_pins fifo_in/S_AXIS]
connect_bd_intf_net [get_bd_intf_pins fifo_out/M_AXIS] [get_bd_intf_pins axi_dma_0/S_AXIS_S2MM]

set m_in [create_bd_intf_port -mode Master -vlnv xilinx.com:interface:axis_rtl:1.0 M_AXIS_IN]
connect_bd_intf_net $m_in [get_bd_intf_pins fifo_in/M_AXIS]
set s_out [create_bd_intf_port -mode Slave -vlnv xilinx.com:interface:axis_rtl:1.0 S_AXIS_OUT]
set_property -dict [list CONFIG.TDATA_NUM_BYTES 16 CONFIG.HAS_TLAST 1 CONFIG.HAS_TKEEP 1 CONFIG.HAS_TREADY 1] $s_out
connect_bd_intf_net $s_out [get_bd_intf_pins fifo_out/S_AXIS]
create_bd_port -dir O -from 31 -to 0 in_count
connect_bd_net [get_bd_pins fifo_in/axis_rd_data_count] [get_bd_ports in_count]

# One clock (pl_clk0) and one reset for everything
set clk [create_bd_port -dir O -type clk clk]
set_property CONFIG.ASSOCIATED_BUSIF {M_AXIS_IN:S_AXIS_OUT} $clk
connect_bd_net [get_bd_pins zynq_ultra_ps_e_0/pl_clk0] $clk \
    [get_bd_pins zynq_ultra_ps_e_0/maxihpm0_fpd_aclk] [get_bd_pins zynq_ultra_ps_e_0/saxihp0_fpd_aclk] \
    [get_bd_pins axi_dma_0/s_axi_lite_aclk] [get_bd_pins axi_dma_0/m_axi_mm2s_aclk] [get_bd_pins axi_dma_0/m_axi_s2mm_aclk] \
    [get_bd_pins fifo_in/s_axis_aclk] [get_bd_pins fifo_out/s_axis_aclk] [get_bd_pins sc_hp/aclk] [get_bd_pins sc_ctl/aclk] \
    [get_bd_pins rst_0/slowest_sync_clk]
connect_bd_net [get_bd_pins zynq_ultra_ps_e_0/pl_resetn0] [get_bd_pins rst_0/ext_reset_in]
connect_bd_net [get_bd_pins rst_0/peripheral_aresetn] [get_bd_pins axi_dma_0/axi_resetn] [get_bd_pins fifo_in/s_axis_aresetn] \
    [get_bd_pins fifo_out/s_axis_aresetn] [get_bd_pins sc_hp/aresetn] [get_bd_pins sc_ctl/aresetn]
set rst_port [create_bd_port -dir O -type rst rst]
set_property CONFIG.POLARITY ACTIVE_HIGH $rst_port
connect_bd_net [get_bd_pins rst_0/peripheral_reset] $rst_port

assign_bd_address
set_property offset $reg_base [get_bd_addr_segs -of_objects [get_bd_addr_spaces zynq_ultra_ps_e_0/Data] -filter {NAME =~ *axi_dma_0*}]
validate_bd_design
save_bd_design
