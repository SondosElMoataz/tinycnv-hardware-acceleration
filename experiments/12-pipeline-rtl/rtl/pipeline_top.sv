// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "start building RTL for best combination setup from results 10, 9, 8 ... continue tell finsih I am leaving you alone"
// TinyCNV as a layer pipeline: one image every FRAME = 256 cycles, every stage on a fixed schedule.
//
//   pixels -> Conv1: 4 weights-wired copies -> ring of 4 rows -> Conv2: 1 weights-wired copy -> two images ->
//   Conv3: 32 packed-DSP groups (pe_group of experiments/synthesis, 1,152 DSPs) -> FC1: 256 LUT MACs -> FC2: wired
//
// Image n arrives in cycles 256n .. 256n+255 (cyc_q counts from reset), 4 pixels (3 x 8 bits each) per cycle in row
// order: cycle 8r + j holds row r, columns 4j .. 4j+3. Stage s works on image n in cycles 256n + OFF_s + 0..255.
// Thresholds are constants (net_pkg, generated); pooling is a 2 x 2 maximum of the 4-bit codes.
module tinycnv_pipeline import net_pkg::*; (
    input  logic            clk_i,
    input  logic            rst_i,
    input  logic            valid_i,      // this frame carries an image (sampled in its first cycle)
    input  logic [95:0]     pix_i,        // pixel i, channel c at bits (3i + c) * 8
    output logic            valid_o,
    output logic [7:0]      image_o,      // frame number of the image
    output logic [10*24-1:0] logits_o
);
    logic [15:0] cyc_q;
    logic [7:0] frame_valid;
    always_ff @(posedge clk_i) begin
        cyc_q <= rst_i ? '0 : cyc_q + 1'b1;
        if (cyc_q[7:0] == 0) frame_valid[cyc_q[10:8]] <= valid_i;
    end

    logic e1_valid, e2_valid, e3_valid, f_valid;
    logic [7:0] e1_img, e2_img, e3_img, f_img;
    logic [3:0] e1_py, e3_q;
    logic [2:0] e1_j, e2_py, e2_px;
    logic [127:0] e1_codes, e2_codes;
    logic [255:0] e3_codes, f_codes;

    stage_conv1 u_conv1 (.clk_i, .cyc_i(cyc_q), .pix_i, .valid_o(e1_valid), .img_o(e1_img), .py_o(e1_py), .j_o(e1_j), .codes_o(e1_codes));
    stage_conv2 u_conv2 (.clk_i, .cyc_i(cyc_q), .valid_i(e1_valid), .py_i(e1_py), .j_i(e1_j), .codes_i(e1_codes),
                         .valid_o(e2_valid), .img_o(e2_img), .py_o(e2_py), .px_o(e2_px), .codes_o(e2_codes));
    stage_conv3 u_conv3 (.clk_i, .cyc_i(cyc_q), .valid_i(e2_valid), .img_i(e2_img), .py_i(e2_py), .px_i(e2_px), .codes_i(e2_codes),
                         .valid_o(e3_valid), .img_o(e3_img), .q_o(e3_q), .codes_o(e3_codes));
    logic fc_valid;
    stage_fc u_fc (.clk_i, .cyc_i(cyc_q), .valid_i(e3_valid), .q_i(e3_q), .codes_i(e3_codes), .fc1_valid_o(f_valid), .fc1_img_o(f_img),
                   .fc1_codes_o(f_codes), .valid_o(fc_valid), .img_o(image_o), .logits_o);
    assign valid_o = fc_valid && frame_valid[image_o[2:0]];
endmodule
