// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "option 3 ... RTL should be fully working flow including the memory interface" (the routed pipeline netlist
// with the AMD IP needed more than the machine's 14 GB to elaborate in xsim)
// Simulation stand-in for experiment 12's tinycnv_pipeline, same ports and timing: a frame every 256 cycles from reset,
// valid_i sampled in its first cycle, 96 pixel bits a cycle, logits 640 cycles after the frame's first pixel. It checks
// that the k-th image it receives equals image k of the DDR file byte for byte; then it gives that image's expected
// logits, otherwise all-ones logits (the testbench then fails). The pipeline itself is checked on all 10,000 test
// images in experiment 12 (Verilator, logits equal the integer reference).
//   plusargs: DDR=<images.hex> EXPECTED=<logits.hex>, the testbench's files
module tinycnv_pipeline (
    input  logic             clk_i,
    input  logic             rst_i,
    input  logic             valid_i,
    input  logic [95:0]      pix_i,
    output logic             valid_o,
    output logic [7:0]       image_o,
    output logic [10*24-1:0] logits_o
);
    logic [31:0] words [256*768];
    logic [239:0] expected [256];
    logic [8*128-1:0] ddr_file, expected_file;
    initial begin
        void'($value$plusargs("DDR=%s", ddr_file));
        void'($value$plusargs("EXPECTED=%s", expected_file));
        $readmemh(ddr_file, words);
        $readmemh(expected_file, expected);
    end

    logic [15:0] cyc_q;
    logic on_q;                              // this frame carries an image
    int received = 0, wrong = 0;
    logic [239:0] result [4];                // logits of frame f at f mod 4
    logic due [4];
    // frame f's logits at cycle 256 f + 640 = frame f + 2, cycle 128
    wire [1:0] slot = cyc_q[9:8] - 2'd2;
    assign valid_o = !rst_i && cyc_q[7:0] == 128 && cyc_q >= 640 && due[slot];
    assign image_o = cyc_q[15:8] - 8'd2;
    assign logits_o = result[slot];
    always @(posedge clk_i) begin
        cyc_q <= rst_i ? '0 : cyc_q + 1'b1;
        if (rst_i) begin
            on_q <= 0;
            due <= '{default: 0};
        end else begin
            automatic logic on = cyc_q[7:0] == 0 ? valid_i : on_q;
            if (valid_o) due[slot] <= 0;
            on_q <= on;
            if (on) begin                    // word cyc[7:0] of image `received`: bytes 12 w .. 12 w + 11
                for (int b = 0; b < 12; b++) begin
                    automatic int a = received * 3072 + 12 * int'(cyc_q[7:0]) + b;
                    if (pix_i[8*b +: 8] !== words[a / 4][8*(a % 4) +: 8]) wrong++;
                end
                if (cyc_q[7:0] == 255) begin
                    result[cyc_q[9:8]] <= wrong == 0 ? expected[received] : '1;
                    due[cyc_q[9:8]] <= 1;
                    if (wrong != 0) $display("image %0d: %0d of 3,072 bytes wrong", received, wrong);
                    received++;
                    wrong = 0;
                end
            end
        end
    end
endmodule
