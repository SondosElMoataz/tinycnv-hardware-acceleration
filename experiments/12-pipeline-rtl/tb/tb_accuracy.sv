// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "can we run it RTL accuracy on the full 10,000 test images it I think
// we need expr-12 to run it and keep it there"
// Streams +IMAGES (at most 255: image_o is 8 bits) images of +PIXELS back to back, one per 256-cycle frame, and prints
// the logits of each: "logits <image> <l0> .. <l9>". run.py pipeline_accuracy compares them with the labels.
`timescale 1ns / 1ps
module tb_accuracy;
    localparam int MAX = 255;
    logic clk = 0, rst = 1;
    always #2 clk = ~clk;

    logic [7:0] pixels [MAX*3072];
    int images = MAX;
    string file;
    initial begin
        void'($value$plusargs("PIXELS=%s", file));
        void'($value$plusargs("IMAGES=%d", images));
        $readmemh(file, pixels, 0, images * 3072 - 1);
        repeat (4) @(posedge clk);
        rst <= 0;
    end

    logic valid, valid_o;
    logic [95:0] pix;
    logic [7:0] image_o;
    logic [10*24-1:0] logits;
    tinycnv_pipeline dut (.clk_i(clk), .rst_i(rst), .valid_i(valid), .pix_i(pix), .valid_o, .image_o, .logits_o(logits));

    wire [15:0] cyc = dut.cyc_q;
    wire [7:0] n = cyc[15:8];
    always_comb begin
        valid = !rst && int'(n) < images;
        pix = '0;
        if (valid)
            for (int i = 0; i < 4; i++)
                for (int c = 0; c < 3; c++)
                    pix[(3*i + c)*8 +: 8] = pixels[int'(n) * 3072 + c * 1024 + int'(cyc[7:3]) * 32 + 4 * int'(cyc[2:0]) + i];
    end

    int done = 0;
    always @(posedge clk) if (!rst) begin
        if (valid_o && int'(image_o) < images) begin
            $write("logits %0d", image_o);
            for (int k = 0; k < 10; k++) $write(" %0d", $signed(logits[k*24 +: 24]));
            $write("\n");
            if (++done == images) $finish;
        end
        if (int'(cyc) > 256 * (images + 6)) begin
            $display("timeout %0d of %0d", done, images);
            $finish;
        end
    end
endmodule
