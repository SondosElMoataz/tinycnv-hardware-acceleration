// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "start building RTL for best combination setup ... continue tell finsih I am leaving you alone"
// Streams the exported images back to back, one per 256-cycle frame, then empty frames, and checks every stage against
// artifacts/seed42-v1/hw: pooled Conv1, Conv2, Conv3 codes and FC1 codes (<i>_outputs.hex) and the logits (<i>_expected.hex).
//   Vtb_pipeline +DIR=artifacts/seed42-v1/hw +IMAGES=16
`timescale 1ns / 1ps
module tb_pipeline;
    localparam int MAX = 16;
    logic clk = 0, rst = 1;
    always #2 clk = ~clk;                   // 4 ns, the implementation clock (SAIF toggle rates)

    logic [7:0] pixels [MAX*3072];
    logic [3:0] outputs [MAX*7232];
    logic [35:0] expected [MAX*28746];
    int images = MAX;
    string dir;
    initial begin
        if (!$value$plusargs("DIR=%s", dir)) dir = "artifacts/seed42-v1/hw";
        void'($value$plusargs("IMAGES=%d", images));
        for (int n = 0; n < images; n++) begin
            $readmemh($sformatf("%s/%0d_pixels.hex", dir, n), pixels, n * 3072, n * 3072 + 3071);
            $readmemh($sformatf("%s/%0d_outputs.hex", dir, n), outputs, n * 7232, n * 7232 + 7231);
            $readmemh($sformatf("%s/%0d_expected.hex", dir, n), expected, n * 28746, n * 28746 + 28745);
        end
`ifdef NETLIST
        #100;                               // global set/reset of glbl.v
`endif
        repeat (4) @(posedge clk);
        rst <= 0;
    end

    // Inputs follow the pipeline's own cycle counter: frame n = image n, cycle 8r + j = row r, columns 4j .. 4j+3.
    logic valid, valid_o;
    logic [95:0] pix;
    logic [7:0] image_o;
    logic [10*24-1:0] logits;
    tinycnv_pipeline dut (.clk_i(clk), .rst_i(rst), .valid_i(valid), .pix_i(pix), .valid_o, .image_o, .logits_o(logits));
`ifdef NETLIST
    logic [15:0] cyc_q = '0;                // the design's counter, rebuilt: the netlist has no hierarchy names
    always @(posedge clk) cyc_q <= rst ? '0 : cyc_q + 1'b1;
    wire [15:0] cyc = cyc_q;
    // Power activity: VCD of the netlist over +WARMUP_NS .. +WINDOW_NS, written by the simulator itself
    // (xsim's log_saif [get_objects -r] over the flat netlist ran 2.5 h without returning).
    longint warm, window;
    initial if ($value$plusargs("WARMUP_NS=%d", warm) && $value$plusargs("WINDOW_NS=%d", window)) begin
        #warm $dumpfile("activity.vcd");
        $dumpvars(0, dut);
        #window $dumpoff;
    end
`else
    wire [15:0] cyc = dut.cyc_q;
`endif
    wire [7:0] n = cyc[15:8];
    always_comb begin
        valid = !rst && int'(n) < images;
        pix = '0;
        if (valid)
            for (int i = 0; i < 4; i++)
                for (int c = 0; c < 3; c++)
                    pix[(3*i + c)*8 +: 8] = pixels[int'(n) * 3072 + c * 1024 + int'(cyc[7:3]) * 32 + 4 * int'(cyc[2:0]) + i];
    end

    int checked [5], bad [5], done = 0;
    function automatic void check(int stage, int image, int value, int want, string what);
        checked[stage]++;
        if (value != want) begin
            if (bad[stage] < 5) $display("mismatch %s image %0d: got %0d, want %0d", what, image, value, want);
            bad[stage]++;
        end
    endfunction
    always @(posedge clk) if (!rst) begin
`ifndef NETLIST                             // stage outputs; the netlist checks the logits only
        if (dut.e1_valid && int'(dut.e1_img) < images)
            for (int p = 0; p < 2; p++)
                for (int c = 0; c < 16; c++)
                    check(0, dut.e1_img, dut.e1_codes[(16*p + c)*4 +: 4],
                          outputs[dut.e1_img * 7232 + c * 256 + dut.e1_py * 16 + 2 * dut.e1_j + p], "conv1");
        if (dut.e2_valid && int'(dut.e2_img) < images)
            for (int c = 0; c < 32; c++)
                check(1, dut.e2_img, dut.e2_codes[c*4 +: 4], outputs[dut.e2_img * 7232 + 4096 + c * 64 + dut.e2_py * 8 + dut.e2_px], "conv2");
        if (dut.e3_valid && int'(dut.e3_img) < images)
            for (int m = 0; m < 64; m++)
                check(2, dut.e3_img, dut.e3_codes[m*4 +: 4], outputs[dut.e3_img * 7232 + 6144 + m * 16 + dut.e3_q], "conv3");
        if (dut.f_valid && int'(dut.f_img) < images)
            for (int k = 0; k < 64; k++)
                check(3, dut.f_img, dut.f_codes[k*4 +: 4], outputs[dut.f_img * 7232 + 7168 + k], "fc1");
`endif
        if (valid_o && int'(image_o) < images) begin
            automatic int prior = bad[4];
            for (int k = 0; k < 10; k++)
                check(4, image_o, $signed(logits[k*24 +: 24]), $signed(expected[image_o * 28746 + 28736 + k][35:4]), "logit");
            if ($isunknown(logits)) bad[4]++;                       // X or Z, which an int would turn into 0
            $display("image %0d at cycle %0d: %s%s", image_o, cyc, bad[4] == prior ? "PASS" : "FAIL",
                     $isunknown(logits) ? " (unknown X/Z bits in the logits)" : "");
            done++;
            if (done == images) begin
                $display("checked conv1 %0d, conv2 %0d, conv3 %0d, fc1 %0d codes, %0d logits", checked[0], checked[1], checked[2],
                         checked[3], checked[4]);
                if (bad.sum() == 0) $display("PASS images=%0d latency=%0d interval=256", images, int'(cyc) - 256 * (images - 1));
                else $display("FAIL conv1 %0d conv2 %0d conv3 %0d fc1 %0d logits %0d", bad[0], bad[1], bad[2], bad[3], bad[4]);
                $finish;
            end
        end
        if (int'(cyc) > 256 * (images + 6)) begin
            $display("FAIL timeout: %0d of %0d images; bad %0d %0d %0d %0d %0d, checked %0d %0d %0d %0d", done, images,
                     bad[0], bad[1], bad[2], bad[3], bad[4], checked[0], checked[1], checked[2], checked[3]);
            $finish;
        end
    end
endmodule
