// The accelerator with its path to external memory: AXI DMA (Vivado IP, simple mode), stream buffers and the unchanged core.
// The host writes packets (stream_adapter.sv) to memory and starts one read and one write transfer per batch over AXI4-Lite.
// The two AXI4 masters go to separate ports of the memory system. One clock for everything.
module accelerator_dma (
    input  logic        clk_i,
    input  logic        rst_ni,  // hold for at least 16 cycles
    input  logic        s_axi_lite_awvalid,
    output logic        s_axi_lite_awready,
    input  logic [9:0]  s_axi_lite_awaddr,
    input  logic        s_axi_lite_wvalid,
    output logic        s_axi_lite_wready,
    input  logic [31:0] s_axi_lite_wdata,
    output logic [1:0]  s_axi_lite_bresp,
    output logic        s_axi_lite_bvalid,
    input  logic        s_axi_lite_bready,
    input  logic        s_axi_lite_arvalid,
    output logic        s_axi_lite_arready,
    input  logic [9:0]  s_axi_lite_araddr,
    output logic        s_axi_lite_rvalid,
    input  logic        s_axi_lite_rready,
    output logic [31:0] s_axi_lite_rdata,
    output logic [1:0]  s_axi_lite_rresp,
    output logic [31:0] m_axi_mm2s_araddr,
    output logic [7:0]  m_axi_mm2s_arlen,
    output logic [2:0]  m_axi_mm2s_arsize,
    output logic [1:0]  m_axi_mm2s_arburst,
    output logic [2:0]  m_axi_mm2s_arprot,
    output logic [3:0]  m_axi_mm2s_arcache,
    output logic        m_axi_mm2s_arvalid,
    input  logic        m_axi_mm2s_arready,
    input  logic [63:0] m_axi_mm2s_rdata,
    input  logic [1:0]  m_axi_mm2s_rresp,
    input  logic        m_axi_mm2s_rlast,
    input  logic        m_axi_mm2s_rvalid,
    output logic        m_axi_mm2s_rready,
    output logic [31:0] m_axi_s2mm_awaddr,
    output logic [7:0]  m_axi_s2mm_awlen,
    output logic [2:0]  m_axi_s2mm_awsize,
    output logic [1:0]  m_axi_s2mm_awburst,
    output logic [2:0]  m_axi_s2mm_awprot,
    output logic [3:0]  m_axi_s2mm_awcache,
    output logic        m_axi_s2mm_awvalid,
    input  logic        m_axi_s2mm_awready,
    output logic [63:0] m_axi_s2mm_wdata,
    output logic [7:0]  m_axi_s2mm_wstrb,
    output logic        m_axi_s2mm_wlast,
    output logic        m_axi_s2mm_wvalid,
    input  logic        m_axi_s2mm_wready,
    input  logic [1:0]  m_axi_s2mm_bresp,
    input  logic        m_axi_s2mm_bvalid,
    output logic        m_axi_s2mm_bready,
    output logic        mm2s_introut,
    output logic        s2mm_introut,
    output logic        error_o
);
    logic rst_1, rst_n;
    always_ff @(posedge clk_i) {rst_n, rst_1} <= {rst_1, rst_ni};

    logic in_valid, in_ready, out_valid, out_ready, out_last;
    logic [63:0] in_data;
    logic [31:0] out_data;
    axi_dma_0 u_dma (
        .s_axi_lite_aclk(clk_i), .m_axi_mm2s_aclk(clk_i), .m_axi_s2mm_aclk(clk_i), .axi_resetn(rst_ni),
        .s_axi_lite_awvalid, .s_axi_lite_awready, .s_axi_lite_awaddr, .s_axi_lite_wvalid, .s_axi_lite_wready, .s_axi_lite_wdata,
        .s_axi_lite_bresp, .s_axi_lite_bvalid, .s_axi_lite_bready, .s_axi_lite_arvalid, .s_axi_lite_arready, .s_axi_lite_araddr,
        .s_axi_lite_rvalid, .s_axi_lite_rready, .s_axi_lite_rdata, .s_axi_lite_rresp,
        .m_axi_mm2s_araddr, .m_axi_mm2s_arlen, .m_axi_mm2s_arsize, .m_axi_mm2s_arburst, .m_axi_mm2s_arprot, .m_axi_mm2s_arcache,
        .m_axi_mm2s_arvalid, .m_axi_mm2s_arready, .m_axi_mm2s_rdata, .m_axi_mm2s_rresp, .m_axi_mm2s_rlast, .m_axi_mm2s_rvalid, .m_axi_mm2s_rready,
        .m_axi_s2mm_awaddr, .m_axi_s2mm_awlen, .m_axi_s2mm_awsize, .m_axi_s2mm_awburst, .m_axi_s2mm_awprot, .m_axi_s2mm_awcache,
        .m_axi_s2mm_awvalid, .m_axi_s2mm_awready, .m_axi_s2mm_wdata, .m_axi_s2mm_wstrb, .m_axi_s2mm_wlast, .m_axi_s2mm_wvalid, .m_axi_s2mm_wready,
        .m_axi_s2mm_bresp, .m_axi_s2mm_bvalid, .m_axi_s2mm_bready,
        .mm2s_prmry_reset_out_n(), .s2mm_prmry_reset_out_n(), .mm2s_introut, .s2mm_introut, .axi_dma_tstvec(),
        .m_axis_mm2s_tdata(in_data), .m_axis_mm2s_tkeep(), .m_axis_mm2s_tvalid(in_valid), .m_axis_mm2s_tready(in_ready), .m_axis_mm2s_tlast(),
        .s_axis_s2mm_tdata(out_data), .s_axis_s2mm_tkeep(4'hF), .s_axis_s2mm_tvalid(out_valid), .s_axis_s2mm_tready(out_ready), .s_axis_s2mm_tlast(out_last));

    logic config_valid, config_threshold, pixel_valid, pixel_ready, busy, result;
    logic [13:0] config_addr;
    logic [71:0] config_data;
    logic [47:0] pixel;
    logic [159:0] logits;
    stream_adapter u_adapter (
        .clk_i, .rst_ni(rst_n), .in_valid_i(in_valid), .in_ready_o(in_ready), .in_data_i(in_data),
        .out_valid_o(out_valid), .out_ready_i(out_ready), .out_data_o(out_data), .out_last_o(out_last), .error_o,
        .config_valid_o(config_valid), .config_threshold_o(config_threshold), .config_addr_o(config_addr), .config_data_o(config_data),
        .pixel_valid_o(pixel_valid), .pixel_ready_i(pixel_ready), .pixel_o(pixel), .busy_i(busy), .result_i(result), .logits_i(logits));
    accelerator u_core (
        .clk_i, .rst_ni(rst_n), .config_valid_i(config_valid), .config_threshold_i(config_threshold), .config_addr_i(config_addr), .config_data_i(config_data),
        .pixel_valid_i(pixel_valid), .pixel_ready_o(pixel_ready), .pixel_i(pixel), .busy_o(busy), .valid_o(result), .logits_o(logits));
endmodule
