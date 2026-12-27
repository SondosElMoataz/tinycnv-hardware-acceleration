// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "create demo folder that read the dataset CIFAR-10 and output foreach
// image a class in text file; it can be run using rtl-v2 or expr-12 ... run rtl only and then test bench files against the
// actual classes; then output accuracy"
// ours-pipeline (experiments/12-pipeline-rtl): streams +IMAGES images of +PIXELS (CHW bytes) back to back, one per 256-cycle
// frame, and writes "<FIRST + image> <argmax of the logits>" per image to +OUT. Same stimulus as tb/tb_accuracy.sv there.
`timescale 1ns / 1ps
module tb_pipeline;
    localparam int MAX = 255;
    logic clk = 0, rst = 1;
    always #2 clk = ~clk;

    logic [7:0] pixels [MAX*3072];
    string pixel_file, out_file;
    int images = MAX, first = 0, out;
    initial begin
        void'($value$plusargs("PIXELS=%s", pixel_file));
        void'($value$plusargs("OUT=%s", out_file));
        void'($value$plusargs("IMAGES=%d", images));
        void'($value$plusargs("FIRST=%d", first));
        $readmemh(pixel_file, pixels, 0, images * 3072 - 1);
        out = $fopen(out_file, "w");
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

    int done = 0, best;
    always @(posedge clk) if (!rst) begin
        if (valid_o && int'(image_o) < images) begin
            best = 0;
            for (int k = 1; k < 10; k++) if ($signed(logits[k*24 +: 24]) > $signed(logits[best*24 +: 24])) best = k;
            $fwrite(out, "%0d %0d\n", first + int'(image_o), best);
            if (++done == images) begin
                $fclose(out);
                $finish;
            end
        end
        if (int'(cyc) > 256 * (images + 6)) begin
            $display("timeout %0d of %0d", done, images);
            $finish;
        end
    end
endmodule
