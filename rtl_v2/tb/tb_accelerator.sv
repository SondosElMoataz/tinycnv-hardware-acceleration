// Loads the trained network, streams CIFAR-10 images back to back and checks all logits. On the RTL it also checks every partial sum,
// and after each image every word of the buffers of Conv2, Conv3, FC1 and FC2, borders included. NETLIST: logits only.
//   +DIR=<vectors> +IMAGES=<n> +GAPS=1 (random pauses between pixels) +RESET=<n> (first abort an image after n cycles)
//   +PERIOD_PS=<clock> +PAUSE=1 ($stop after the first result, so that activity can be recorded in steady state)
`timescale 1ns / 1ps
module tb_accelerator;
    import plan_pkg::*;
    logic clk = 0, rst_n = 0, config_valid = 0, config_threshold = 0, pixel_valid = 0, pixel_ready, busy, valid;
    logic [13:0] config_addr = 0;
    logic [71:0] config_data = 0;
    logic [47:0] pixel = 0;
    logic [159:0] logits, golden;
    accelerator dut (
        .clk_i(clk), .rst_ni(rst_n), .config_valid_i(config_valid), .config_threshold_i(config_threshold), .config_addr_i(config_addr), .config_data_i(config_data),
        .pixel_valid_i(pixel_valid), .pixel_ready_o(pixel_ready), .pixel_i(pixel), .busy_o(busy), .valid_o(valid), .logits_o(logits));
    int period_ps = 4000, pause = 0;
    initial begin
        void'($value$plusargs("PERIOD_PS=%d", period_ps));
        void'($value$plusargs("PAUSE=%d", pause));
        forever #(period_ps / 2000.0) clk = ~clk;
    end

    string dir;
    int images = 1, gaps = 0, abort = 0, cycle = 0, sent = 0, first_sent [0:63], last_sent [0:63];
    bit ready = 0;
    always @(posedge clk) cycle <= cycle + 1;

    // Inputs change at the falling edge; pixel_ready is sampled just before the rising edge.
    task automatic send_image(int index, int count);
        int file, status;
        file = $fopen($sformatf("%s/%0d/pixels.txt", dir, index), "r");
        if (file == 0) $fatal(1, "missing pixels of image %0d", index);
        for (int i = 0; i < count; i++) begin
            while (gaps != 0 && $urandom_range(3) == 0) @(negedge clk);
            status = $fscanf(file, "%h\n", pixel);
            if (status != 1) $fatal(1, "bad pixel line");
            pixel_valid = 1;
            #0.5;
            while (!pixel_ready) begin
                @(negedge clk);
                #0.5;
            end
            if (i == 0) first_sent[index] = cycle;
            last_sent[index] = cycle;
            @(negedge clk);
            pixel_valid = 0;
        end
        $fclose(file);
    endtask

    initial begin
        int file, count, status, kind;
        if (!$value$plusargs("DIR=%s", dir)) dir = ".";
        void'($value$plusargs("IMAGES=%d", images));
        void'($value$plusargs("GAPS=%d", gaps));
        void'($value$plusargs("RESET=%d", abort));
        #200 @(negedge clk);  // global set/reset of a netlist
        rst_n = 1;
        file = $fopen({dir, "/config.txt"}, "r");
        if (file == 0) $fatal(1, "missing %s/config.txt", dir);
        status = $fscanf(file, "%d\n", count);
        for (int i = 0; i < count; i++) begin
            status = $fscanf(file, "%d %h %h\n", kind, config_addr, config_data);
            if (status != 3) $fatal(1, "bad config line %0d", i);
            config_threshold = kind == 1;
            config_valid = 1;
            @(negedge clk);
        end
        config_valid = 0;
        repeat (100) @(negedge clk);
        if (abort != 0) begin  // reset in the middle of Conv1, then in the middle of the pixels
            send_image(1, 512);
            repeat (abort) @(negedge clk);
            rst_n = 0;
            @(negedge clk);
            rst_n = 1;
            send_image(1, 100);
            rst_n = 0;
            @(negedge clk);
            rst_n = 1;
        end
        ready = 1;
        for (int i = 0; i < images; i++) begin
            send_image(i, 512);
            sent++;
        end
    end

    int done = 0, previous = 0, sums = 0, words = 0, start_cycle = 0, latency = 0, interval = 0;
    string layers = "";
`ifndef NETLIST
    int answers = 0, results = 0, step = 0, status_a;
    logic [PORTS*18-1:0] expected;
    logic [PORTS-1:0] mask;
    always @(negedge clk) if (ready && dut.start) begin
        if (dut.layer == 0) begin
            answers = $fopen($sformatf("%s/%0d/expected.txt", dir, done), "r");
            if (answers == 0) $fatal(1, "missing sums");
            start_cycle = cycle;
            layers = "";
        end
        status_a = $fscanf(answers, "%d\n", results);
        step = cycle;
    end
    always @(negedge clk) if (ready && dut.line_valid) begin
        status_a = $fscanf(answers, "%h %h\n", mask, expected);
        if (status_a != 2) $fatal(1, "bad answer");
        for (int p = 0; p < PORTS; p++) if (mask[p]) begin
            sums++;
            if (dut.sum[p*18 +: 18] !== expected[p*18 +: 18])
                $fatal(1, "image %0d layer %0d line %0d port %0d: %h, expected %h", done, dut.layer, dut.line, p, dut.sum[p*18 +: 18], expected[p*18 +: 18]);
        end
        results--;
        if (dut.line_last) begin
            if (results != 0) $fatal(1, "layer %0d: %0d lines missing", dut.layer, results);
            layers = $sformatf("%s%s%0d", layers, dut.layer == 0 ? "" : "/", cycle - step);
        end
    end
    // Shadow of the feature memory from its write ports.
    logic [15:0] shadow [0:BANKS*DEPTH-1];
    initial for (int i = 0; i < BANKS*DEPTH; i++) shadow[i] = '0;
    always @(negedge clk) for (int b = 0; b < BANKS; b++)
        if (dut.write[b]) shadow[b*DEPTH + int'(dut.write_addr[b*AW +: AW])] = dut.write_data[b*16 +: 16];
    task automatic check_buffer(int index);
        int file, count, status, bank, address;
        logic [15:0] want;
        file = $fopen($sformatf("%s/%0d/buffer.txt", dir, index), "r");
        status = $fscanf(file, "%d\n", count);
        if (status != 1) $fatal(1, "missing buffer contents");
        for (int i = 0; i < count; i++) begin
            status = $fscanf(file, "%d %h %h\n", bank, address, want);
            if (status != 3) $fatal(1, "bad buffer line");
            words++;
            if (shadow[bank*DEPTH + address] !== want)
                $fatal(1, "image %0d bank %0d address %0d: %h, expected %h", index, bank, address, shadow[bank*DEPTH + address], want);
        end
        $fclose(file);
    endtask
`endif

    int answer, status_l;
    always @(negedge clk) if (ready && valid) begin
        answer = $fopen($sformatf("%s/%0d/logits.txt", dir, done), "r");
        status_l = $fscanf(answer, "%h\n", golden);
        if (status_l != 1 || logits !== golden) $fatal(1, "image %0d: logits %h, expected %h", done, logits, golden);
        $fclose(answer);
`ifndef NETLIST
        check_buffer(done);
        if (cycle - start_cycle > latency) latency = cycle - start_cycle;
`endif
        interval = cycle - previous;
        previous = cycle;
        if (done == 0) $display("first image: %0d cycles from the first pixel, %0d from the last pixel to the logits", cycle - first_sent[0], cycle - last_sent[0]);
        done++;
        if (pause != 0 && done == 1) $stop;
        if (done == images) begin
            $display("PASS images=%0d sums=%0d words=%0d latency=%0d interval=%0d layers=%s", images, sums, words, latency, interval, layers);
            $finish;
        end
    end
    initial begin
        #1 wait (ready);
        while (cycle < 200000 + 20000 * images) @(negedge clk);
        $fatal(1, "timeout: %0d of %0d images", done, images);
    end
endmodule
