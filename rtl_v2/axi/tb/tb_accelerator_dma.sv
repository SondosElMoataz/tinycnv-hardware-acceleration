// End to end, memory to memory: writes packets into a DDR model, programs the DMA over AXI4-Lite as a driver would, and compares the
// logits that arrive in the memory with the exported golden ones. The first batch only loads the network; the second is measured.
//   +DIR=<vectors> +IMAGES=<n>
//   +LATENCY=<cycles from a read address to its first beat> +RATE=<percent of the port's bandwidth, reads and writes>
//   +RANDOM=1   random gaps on every channel and pauses of up to 600 cycles
//   +SERIAL=1   load an image only when the previous result is out (no overlap)
//   +RELOAD=1   send the whole network again before every image
//   +HOLD=<n>   the memory accepts no write data for the first n cycles of the measured batch
//   +PERIOD_PS=<clock> +PAUSE=1 ($stop after results 2 and 4, to record activity in steady state)
`timescale 1ns / 1ps
module tb_accelerator_dma;
    localparam int INPUT = 32'h1000_0000, OUTPUT = 32'h2000_0000, CONFIG_WORDS = 14918, IMAGE = 512, RECORD = 32;
    logic clk = 0, rst_n = 0;
    int period_ps = 4000, images = 16, latency = 40, rate = 100, random = 0, serial = 0, reload = 0, hold = 0, pause = 0;
    string dir;
    initial begin
        void'($value$plusargs("PERIOD_PS=%d", period_ps));
        forever #(period_ps / 2000.0) clk = ~clk;
    end
    int cycle = 0;
    always @(posedge clk) cycle <= cycle + 1;

    logic awvalid_l = 0, awready_l, wvalid_l = 0, wready_l, bvalid_l, arvalid_l = 0, arready_l, rvalid_l, mm2s_irq, s2mm_irq, error;
    logic [9:0] awaddr_l = 0, araddr_l = 0;
    logic [31:0] wdata_l = 0, rdata_l;
    logic [1:0] bresp_l, rresp_l;
    logic [31:0] araddr, awaddr;
    logic [7:0] arlen, awlen, wstrb;
    logic [2:0] arsize, awsize, arprot, awprot;
    logic [1:0] arburst, awburst;
    logic [3:0] arcache, awcache;
    logic arvalid, arready = 0, rlast = 0, rvalid = 0, rready, awvalid, awready = 0, wlast, wvalid, wready = 0, bvalid = 0, bready;
    logic [63:0] rdata = 0, wdata;
    accelerator_dma dut (
        .clk_i(clk), .rst_ni(rst_n),
        .s_axi_lite_awvalid(awvalid_l), .s_axi_lite_awready(awready_l), .s_axi_lite_awaddr(awaddr_l), .s_axi_lite_wvalid(wvalid_l), .s_axi_lite_wready(wready_l),
        .s_axi_lite_wdata(wdata_l), .s_axi_lite_bresp(bresp_l), .s_axi_lite_bvalid(bvalid_l), .s_axi_lite_bready(1'b1), .s_axi_lite_arvalid(arvalid_l),
        .s_axi_lite_arready(arready_l), .s_axi_lite_araddr(araddr_l), .s_axi_lite_rvalid(rvalid_l), .s_axi_lite_rready(1'b1), .s_axi_lite_rdata(rdata_l), .s_axi_lite_rresp(rresp_l),
        .m_axi_mm2s_araddr(araddr), .m_axi_mm2s_arlen(arlen), .m_axi_mm2s_arsize(arsize), .m_axi_mm2s_arburst(arburst), .m_axi_mm2s_arprot(arprot), .m_axi_mm2s_arcache(arcache),
        .m_axi_mm2s_arvalid(arvalid), .m_axi_mm2s_arready(arready), .m_axi_mm2s_rdata(rdata), .m_axi_mm2s_rresp(2'b00), .m_axi_mm2s_rlast(rlast), .m_axi_mm2s_rvalid(rvalid), .m_axi_mm2s_rready(rready),
        .m_axi_s2mm_awaddr(awaddr), .m_axi_s2mm_awlen(awlen), .m_axi_s2mm_awsize(awsize), .m_axi_s2mm_awburst(awburst), .m_axi_s2mm_awprot(awprot), .m_axi_s2mm_awcache(awcache),
        .m_axi_s2mm_awvalid(awvalid), .m_axi_s2mm_awready(awready), .m_axi_s2mm_wdata(wdata), .m_axi_s2mm_wstrb(wstrb), .m_axi_s2mm_wlast(wlast), .m_axi_s2mm_wvalid(wvalid),
        .m_axi_s2mm_wready(wready), .m_axi_s2mm_bresp(2'b00), .m_axi_s2mm_bvalid(bvalid), .m_axi_s2mm_bready(bready),
        .mm2s_introut(mm2s_irq), .s2mm_introut(s2mm_irq), .error_o(error));

    // --- Memory ---------------------------------------------------------------------------------------
    logic [63:0] source [];      // at INPUT
    logic [31:0] sink [];        // at OUTPUT
    int unsigned r_address [$], w_address [$];
    int r_beats [$], r_ready [$], w_beats [$], b_ready [$];
    int beats_read = 0, beats_written = 0, r_tokens = 0, w_tokens = 0, r_pause = 0, w_pause = 0, hold_until = 0, last_response = 0, read_stalls = 0;
    function automatic bit luck(int percent);
        return random == 0 || int'($urandom_range(99)) < percent;
    endfunction
    function automatic void check_burst(string what, int unsigned address, logic [7:0] len, logic [2:0] size, logic [1:0] burst);
        if (size != 3 || burst != 1 || address % 8 != 0 || address / 4096 != (address + int'(len) * 8) / 4096)
            $fatal(1, "bad %s burst: address %h len %0d size %0d type %0d", what, address, len, size, burst);
    endfunction
    always @(posedge clk) if (rst_n) begin
        // Read: bursts are answered in order; the latency of a burst runs while earlier ones are served.
        if (arvalid && arready) begin
            check_burst("read", araddr, arlen, arsize, arburst);
            r_address.push_back(araddr);
            r_beats.push_back(int'(arlen) + 1);
            r_ready.push_back(cycle + latency);
        end
        arready <= r_beats.size() < 8 && luck(50);
        if (r_tokens < 200) r_tokens = r_tokens + rate;
        if (r_pause > 0) r_pause--;
        else if (random != 0 && $urandom_range(999) == 0) r_pause = $urandom_range(600);
        if (rvalid && rready) beats_read++;
        if (!rvalid || rready) begin
            rvalid <= 0;
            if (r_beats.size() != 0 && cycle >= r_ready[0] && r_tokens >= 100 && r_pause == 0 && luck(80)) begin
                automatic int unsigned index = (r_address[0] - INPUT) / 8;
                if (index >= source.size()) $fatal(1, "read outside the batch: %h", r_address[0]);
                rvalid <= 1;
                rdata <= source[index];
                rlast <= r_beats[0] == 1;
                r_tokens = r_tokens - 100;
                r_address[0] += 8;
                r_beats[0]--;
                if (r_beats[0] == 0) begin
                    void'(r_address.pop_front());
                    void'(r_beats.pop_front());
                    void'(r_ready.pop_front());
                end
            end
        end
        // Write
        if (awvalid && awready) begin
            check_burst("write", awaddr, awlen, awsize, awburst);
            w_address.push_back(awaddr);
            w_beats.push_back(int'(awlen) + 1);
        end
        awready <= w_beats.size() < 4 && luck(50);
        if (w_tokens < 200) w_tokens = w_tokens + rate;
        if (w_pause > 0) w_pause--;
        else if (random != 0 && $urandom_range(999) == 0) w_pause = $urandom_range(600);
        if (wvalid && wready) begin
            automatic int unsigned index;
            if (w_beats.size() == 0) $fatal(1, "write data without an address");
            index = (w_address[0] - OUTPUT) / 4;
            if (index + 1 >= sink.size()) $fatal(1, "write outside the results: %h", w_address[0]);
            for (int i = 0; i < 8; i++) if (wstrb[i]) sink[index + i / 4][(i % 4) * 8 +: 8] = wdata[i*8 +: 8];
            beats_written++;
            w_tokens = w_tokens - 100;
            w_address[0] += 8;
            w_beats[0]--;
            if (wlast != (w_beats[0] == 0)) $fatal(1, "wlast does not match the burst length");
            if (w_beats[0] == 0) begin
                void'(w_address.pop_front());
                void'(w_beats.pop_front());
                b_ready.push_back(cycle + latency);
            end
        end
        wready <= w_beats.size() != 0 && w_tokens >= 100 && cycle >= hold_until && w_pause == 0 && luck(80);
        if (bvalid && bready) last_response = cycle;
        if (!bvalid || bready) begin
            bvalid <= 0;
            if (b_ready.size() != 0 && cycle >= b_ready[0]) begin
                bvalid <= 1;
                void'(b_ready.pop_front());
            end
        end
        if (error) $fatal(1, "the adapter reports a bad header");
    end

    // --- Driver ---------------------------------------------------------------------------------------
    localparam int MM2S = 'h00, S2MM = 'h30, CONTROL = 0, STATUS = 4, ADDRESS = 'h18, LENGTH = 'h28;
    task automatic write_register(int address, int value);
        @(negedge clk);
        {awaddr_l, wdata_l, awvalid_l, wvalid_l} = {10'(address), value, 2'b11};
        while (awvalid_l || wvalid_l) begin
            logic aw, w;
            #0.5 {aw, w} = {awready_l, wready_l};
            @(negedge clk);
            if (aw) awvalid_l = 0;
            if (w) wvalid_l = 0;
        end
        while (!bvalid_l) @(posedge clk);
        if (bresp_l != 0) $fatal(1, "register write refused");
    endtask
    task automatic read_register(int address, output int value);
        logic taken;
        @(negedge clk);
        {araddr_l, arvalid_l} = {10'(address), 1'b1};
        do begin
            #0.5 taken = arready_l;
            @(negedge clk);
        end while (!taken);
        arvalid_l = 0;
        #0.5;
        while (!rvalid_l) begin
            @(negedge clk);
            #0.5;
        end
        value = rdata_l;
    endtask
    task automatic wait_done(int channel);
        int status;
        do read_register(channel + STATUS, status); while (!status[1] && status[6:4] == 0);
        if (status[6:4] != 0) $fatal(1, "DMA channel %0h reports an error: status %h", channel, status);
        write_register(channel + STATUS, 'h1000);
    endtask

    // --- Packets --------------------------------------------------------------------------------------
    logic [63:0] network [];
    function automatic logic [63:0] header(int kind, int count, bit last);
        return {32'(count), 28'd0, 1'(serial != 0), last, 2'(kind)};
    endfunction
    task automatic read_network();
        int file, count, kind, status;
        logic [13:0] address;
        logic [71:0] data;
        file = $fopen({dir, "/config.txt"}, "r");
        if (file == 0) $fatal(1, "missing config.txt");
        status = $fscanf(file, "%d\n", count);
        if (count != CONFIG_WORDS) $fatal(1, "unexpected configuration size %0d", count);
        network = new[1 + 2 * count];
        network[0] = header(1, count, 0);
        for (int i = 0; i < count; i++) begin
            status = $fscanf(file, "%d %h %h\n", kind, address, data);
            if (status != 3) $fatal(1, "bad config line");
            network[1 + 2*i] = data[63:0];
            network[2 + 2*i] = {41'd0, 1'(kind == 1), address, data[71:64]};
        end
        $fclose(file);
    endtask
    task automatic read_image(int index, int at);
        int file, status;
        logic [47:0] pixels;
        file = $fopen($sformatf("%s/%0d/pixels.txt", dir, index % 16), "r");
        if (file == 0) $fatal(1, "missing pixels");
        for (int i = 0; i < IMAGE; i++) begin
            status = $fscanf(file, "%h\n", pixels);
            if (status != 1) $fatal(1, "bad pixel line");
            source[at + i] = {16'd0, pixels};
        end
        $fclose(file);
    endtask

    int started, network_cycles, wrong = 0, at, file_g, status_g, first_read = -1, reads_before;
    logic [159:0] golden, got;
    int unsigned stamp [], starved [];
    always @(posedge clk) if (arvalid && first_read < 0) first_read = cycle;
    initial begin
        if (!$value$plusargs("DIR=%s", dir)) dir = ".";
        void'($value$plusargs("IMAGES=%d", images));
        void'($value$plusargs("LATENCY=%d", latency));
        void'($value$plusargs("RATE=%d", rate));
        void'($value$plusargs("RANDOM=%d", random));
        void'($value$plusargs("SERIAL=%d", serial));
        void'($value$plusargs("RELOAD=%d", reload));
        void'($value$plusargs("HOLD=%d", hold));
        void'($value$plusargs("PAUSE=%d", pause));
        sink = new[images * 8 + 2];
        foreach (sink[i]) sink[i] = 'x;
        read_network();
        #200 repeat (20) @(negedge clk);
        rst_n = 1;
        repeat (100) @(negedge clk);
        // Batch 1: the network
        source = network;
        write_register(MM2S + CONTROL, 1);
        write_register(S2MM + CONTROL, 1);
        started = cycle;
        write_register(MM2S + ADDRESS, INPUT);
        write_register(MM2S + LENGTH, source.size() * 8);
        wait_done(MM2S);
        network_cycles = cycle - started;
        // Batch 2: the images
        if (reload == 0) begin
            source = new[1 + images * IMAGE];
            source[0] = header(2, images, 1);
            for (int n = 0; n < images; n++) read_image(n, 1 + n * IMAGE);
        end else begin
            source = new[images * (network.size() + 1 + IMAGE)];
            at = 0;
            for (int n = 0; n < images; n++) begin
                foreach (network[i]) source[at + i] = network[i];
                source[at + network.size()] = header(2, 1, n == images - 1);
                read_image(n, at + network.size() + 1);
                at += network.size() + 1 + IMAGE;
            end
        end
        repeat (600) @(negedge clk);
        reads_before = beats_read;
        first_read = -1;
        hold_until = cycle + hold;
        write_register(S2MM + ADDRESS, OUTPUT);
        write_register(S2MM + LENGTH, images * RECORD);
        write_register(MM2S + ADDRESS, INPUT);
        write_register(MM2S + LENGTH, source.size() * 8);
        if (pause != 0) begin
            wait (beats_written >= 2 * RECORD / 8) $stop;
            wait (beats_written >= 4 * RECORD / 8) $stop;
        end
        wait_done(S2MM);
        wait_done(MM2S);
        // Results
        stamp = new[images];
        starved = new[images];
        for (int n = 0; n < images; n++) begin
            file_g = $fopen($sformatf("%s/%0d/logits.txt", dir, n % 16), "r");
            status_g = $fscanf(file_g, "%h\n", golden);
            if (status_g != 1) $fatal(1, "missing logits");
            $fclose(file_g);
            for (int i = 0; i < 5; i++) got[i*32 +: 32] = sink[n*8 + i];
            if (got !== golden || sink[n*8 + 5] !== n) begin
                $display("image %0d (record %0d): %h, expected %h", n, sink[n*8 + 5], got, golden);
                wrong++;
            end
            starved[n] = sink[n*8 + 6];
            stamp[n] = sink[n*8 + 7];
        end
        if (beats_written != images * RECORD / 8) $fatal(1, "%0d beats written", beats_written);
        if (beats_read - reads_before != source.size()) $fatal(1, "%0d beats read", beats_read - reads_before);
        if (wrong != 0) $fatal(1, "%0d of %0d images wrong", wrong, images);
        at = images > 4 ? 2 : 0;  // the first images still find an empty pipeline
        $display("PASS images=%0d total=%0d interval=%0d starved=%0d network=%0d beats_in=%0d beats_out=%0d", images, last_response - first_read,
                 images > 1 ? (stamp[images-1] - stamp[at] + (images - 1 - at) / 2) / (images - 1 - at) : 0, starved[images-1] - starved[0], network_cycles,
                 source.size(), beats_written);
        $finish;
    end
    initial begin
        #1;
        while (cycle < 400000 + images * (reload != 0 ? 200000 : 20000)) @(negedge clk);
        $fatal(1, "timeout: %0d result beats", beats_written);
    end
endmodule
