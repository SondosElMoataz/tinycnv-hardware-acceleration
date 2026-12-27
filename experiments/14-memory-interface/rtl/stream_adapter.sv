// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes start new experiment with AXI DMA, FIFO ... make sure AXI DMA and fifo simulated as same as chip"
// Between the AXIS data FIFOs and experiment 12's pipeline (one image per 256-cycle frame, 4 pixels = 96 bits a cycle).
//
// stream_in: an image is 192 FIFO words of 128 bits (3,072 HWC bytes). A frame carries an image only if all 192 words
// are in the FIFO when it starts; otherwise it stays empty (a bubble). In a frame, 3 words are read every 4 cycles and
// cut into 4 words of 96 bits. Its counter runs one cycle ahead of the pipeline's (pix_o is a register).
module stream_in (
    input  logic         clk_i,
    input  logic         rst_i,
    input  logic [127:0] tdata_i,
    input  logic         tvalid_i,
    input  logic         tlast_i,
    output logic         tready_o,
    input  logic [31:0]  count_i,        // words in the FIFO (axis_rd_data_count)
    output logic         valid_o,        // pipeline valid_i
    output logic [95:0]  pix_o,          // pipeline pix_i
    output logic         last_seen_o,    // the last word of the DMA transfer has been read
    output logic [7:0]   last_frame_o,   // frame of the image that held it
    output logic         started_o       // a frame has carried an image since reset
);
    logic [15:0] lead_q;                 // the pipeline's cyc_q + 1
    logic on_q;
    logic [127:0] prev_q;
    wire on = lead_q[7:0] == 0 ? count_i >= 192 : on_q;
    wire [1:0] ph = lead_q[1:0];
    assign tready_o = on && ph != 2'd3;
    assign valid_o = on_q;
    always_ff @(posedge clk_i) begin
        lead_q <= rst_i ? 16'd1 : lead_q + 1'b1;
        on_q <= !rst_i && on;
        if (tready_o) prev_q <= tdata_i;
        case (ph)
            2'd0: pix_o <= tdata_i[95:0];
            2'd1: pix_o <= {tdata_i[63:0], prev_q[127:96]};
            2'd2: pix_o <= {tdata_i[31:0], prev_q[127:64]};
            2'd3: pix_o <= prev_q[127:32];
        endcase
        if (!on) pix_o <= '0;
        started_o <= !rst_i && (started_o || on_q);
        if (rst_i) last_seen_o <= 1'b0;
        else if (tready_o && tvalid_i && tlast_i) begin
            last_seen_o <= 1'b1;
            last_frame_o <= lead_q[15:8];
        end
    end
endmodule

// stream_out: the logits of an image as 2 words of 128 bits (bits 239:0, then 16 zero bits); TLAST on the image whose
// input held the DMA's last word, which ends the S2MM transfer. Outputs before the first image are dropped: the routed
// pipeline gives 6 spurious ones right after reset (experiment 12, netlist simulation).
module stream_out (
    input  logic         clk_i,
    input  logic         rst_i,
    input  logic         valid_i,
    input  logic         started_i,
    input  logic [7:0]   image_i,
    input  logic [239:0] logits_i,
    input  logic         last_seen_i,
    input  logic [7:0]   last_frame_i,
    output logic [127:0] tdata_o,
    output logic         tvalid_o,
    output logic         tlast_o,
    input  logic         tready_i
);
    logic [255:0] word_q;
    logic [1:0] left_q;                  // words still to send
    logic last_q;
    assign tdata_o = left_q == 2 ? word_q[127:0] : word_q[255:128];
    assign tvalid_o = left_q != 0;
    assign tlast_o = left_q == 1 && last_q;
    always_ff @(posedge clk_i) begin
        if (rst_i) left_q <= '0;
        else if (valid_i && started_i) begin
            word_q <= {16'd0, logits_i};
            last_q <= last_seen_i && image_i == last_frame_i;
            left_q <= 2'd2;
        end else if (tvalid_o && tready_i) left_q <= left_q - 1'b1;
    end
endmodule

// The whole system: the block design (PS, AXI DMA, FIFOs) and the pipeline. No ports: images and logits are in DDR.
// tinycnv_pipeline is experiment 12's RTL in implementation and its routed netlist in simulation (run.py sim).
module system_top;
    logic clk, rst, in_valid, in_ready, in_last, out_valid, out_ready, out_last, pipe_valid, valid_o, last_seen, started;
    logic [127:0] in_data, out_data;
    logic [31:0] in_count;
    logic [95:0] pix;
    logic [7:0] image_o, last_frame;
    logic [239:0] logits;
    memsys u_bd (.clk, .rst, .in_count,
                 .M_AXIS_IN_tdata(in_data), .M_AXIS_IN_tvalid(in_valid), .M_AXIS_IN_tready(in_ready), .M_AXIS_IN_tlast(in_last),
                 .S_AXIS_OUT_tdata(out_data), .S_AXIS_OUT_tvalid(out_valid), .S_AXIS_OUT_tready(out_ready),
                 .S_AXIS_OUT_tlast(out_last), .S_AXIS_OUT_tkeep('1));
    stream_in u_in (.clk_i(clk), .rst_i(rst), .tdata_i(in_data), .tvalid_i(in_valid), .tlast_i(in_last), .tready_o(in_ready),
                    .count_i(in_count), .valid_o(pipe_valid), .pix_o(pix), .last_seen_o(last_seen), .last_frame_o(last_frame),
                    .started_o(started));
    tinycnv_pipeline u_pipe (.clk_i(clk), .rst_i(rst), .valid_i(pipe_valid), .pix_i(pix), .valid_o, .image_o, .logits_o(logits));
    stream_out u_out (.clk_i(clk), .rst_i(rst), .valid_i(valid_o), .started_i(started), .image_i(image_o), .logits_i(logits), .last_seen_i(last_seen),
                      .last_frame_i(last_frame), .tdata_o(out_data), .tvalid_o(out_valid), .tlast_o(out_last), .tready_i(out_ready));
endmodule
