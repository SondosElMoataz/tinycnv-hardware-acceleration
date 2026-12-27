// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "create demo folder that read the dataset CIFAR-10 and output foreach
// image a class in text file; it can be run using rtl-v2 or expr-12 ... run rtl only and then test bench files against the
// actual classes; then output accuracy"
// ours-layer-reused (rtl_v2/accelerator.sv): loads the network from +CONFIG, streams +IMAGES images of +PIXELS (512 words of
// two RGB pixels each) and writes "<FIRST + n> <argmax of the logits>" per image to +OUT.
`timescale 1ns / 1ps
module tb_layer_reused;
    localparam int MAX = 255;
    logic clk = 0, rst_n = 0, config_valid = 0, config_threshold = 0, pixel_valid = 0, pixel_ready, busy, valid;
    logic [13:0] config_addr = 0;
    logic [71:0] config_data = 0;
    logic [47:0] pixel = 0;
    logic [159:0] logits;
    accelerator dut (
        .clk_i(clk), .rst_ni(rst_n), .config_valid_i(config_valid), .config_threshold_i(config_threshold), .config_addr_i(config_addr), .config_data_i(config_data),
        .pixel_valid_i(pixel_valid), .pixel_ready_o(pixel_ready), .pixel_i(pixel), .busy_o(busy), .valid_o(valid), .logits_o(logits));
    always #2 clk = ~clk;

    logic [47:0] pixels [MAX*512];
    string config_file, pixel_file, out_file;
    int images = MAX, first = 0, out, cycle = 0;
    always @(posedge clk) cycle <= cycle + 1;

    initial begin
        int file, count, status, kind;
        void'($value$plusargs("CONFIG=%s", config_file));
        void'($value$plusargs("PIXELS=%s", pixel_file));
        void'($value$plusargs("OUT=%s", out_file));
        void'($value$plusargs("IMAGES=%d", images));
        void'($value$plusargs("FIRST=%d", first));
        $readmemh(pixel_file, pixels, 0, images * 512 - 1);
        out = $fopen(out_file, "w");
        #200 @(negedge clk);
        rst_n = 1;
        file = $fopen(config_file, "r");
        status = $fscanf(file, "%d\n", count);
        for (int i = 0; i < count; i++) begin
            status = $fscanf(file, "%d %h %h\n", kind, config_addr, config_data);
            config_threshold = kind == 1;
            config_valid = 1;
            @(negedge clk);
        end
        config_valid = 0;
        repeat (100) @(negedge clk);
        for (int i = 0; i < images * 512; i++) begin
            pixel = pixels[i];
            pixel_valid = 1;
            #0.5;
            while (!pixel_ready) begin
                @(negedge clk);
                #0.5;
            end
            @(negedge clk);
            pixel_valid = 0;
        end
    end

    int done = 0, best;
    always @(negedge clk) if (valid) begin
        best = 0;
        for (int k = 1; k < 10; k++) if ($signed(logits[k*16 +: 16]) > $signed(logits[best*16 +: 16])) best = k;
        $fwrite(out, "%0d %0d\n", first + done, best);
        if (++done == images) begin
            $fclose(out);
            $finish;
        end
    end
    initial begin
        while (cycle < 200000 + 20000 * images) @(negedge clk);
        $display("timeout %0d of %0d", done, images);
        $finish;
    end
endmodule
