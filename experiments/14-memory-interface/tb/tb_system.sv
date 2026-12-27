// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes start new experiment with AXI DMA, FIFO ... make sure AXI DMA and fifo simulated as same as chip"
// The whole system in xsim: the PS VIP loads the images into its DDR model, programs the AXI DMA over HPM0 as software
// would (S2MM first, then MM2S, simple mode), waits for the S2MM transfer to finish and checks the logits in DDR.
// Measures: frames with and without an image (bubbles), FIFO underruns, interval and latency from the DMA start.
//   plusargs: DDR=<images.hex> EXPECTED=<logits.hex> IMAGES=<n> LATENCY=<0..3> REG=<base> IN=<addr> OUT=<addr>
`timescale 1ns / 1ps
module tb_system;
    system_top dut ();
`define PS dut.u_bd.zynq_ultra_ps_e_0.inst

    logic [239:0] expected [256];
    int images, latency;
    logic [31:0] reg_base, in_addr, out_addr;
    logic [8*128-1:0] ddr_file, expected_file;     // the VIP takes file names as reg [max_chars*8-1:0], max_chars = 128

    // cycle counter and measurements on the 250 MHz clock
    longint cyc = 0, t_start = -1, t_first_in = -1, t_first_out = -1, t_last_out = -1;
    int frames_on = 0, bubbles = 0, underruns = 0, outputs = 0;
    always @(posedge dut.clk) begin
        cyc++;
        if (!dut.rst && t_start >= 0) begin
            if (dut.u_in.lead_q[7:0] == 0) begin
                if (dut.u_in.on) begin
                    if (t_first_in < 0) t_first_in = cyc;
                    frames_on++;
                end else if (frames_on > 0 && frames_on < images) bubbles++;
            end
            if (dut.u_in.tready_o && !dut.u_in.tvalid_i) underruns++;
            if (dut.valid_o && dut.started) begin
                if (t_first_out < 0) t_first_out = cyc;
                t_last_out = cyc;
                outputs++;
            end
        end
    end

    // the logits as they leave the FPGA: data beats of the HP0 write channel (only S2MM writes)
    logic [127:0] hp_w [512];
    int beats = 0;
    always @(posedge dut.clk)
        if (dut.u_bd.sc_hp_M00_AXI_WVALID && dut.u_bd.sc_hp_M00_AXI_WREADY) hp_w[beats++] = dut.u_bd.sc_hp_M00_AXI_WDATA;

    task automatic write_reg(input logic [31:0] offset, input logic [31:0] value);
        logic [1:0] resp;
        `PS.write_data(reg_base + offset, 4, value, resp);
    endtask
    task automatic read_reg(input logic [31:0] offset, output logic [31:0] value);
        logic [2047:0] data;
        logic [1:0] resp;
        `PS.read_data(reg_base + offset, 4, data, resp);
        value = data[8 * (offset % 16) +: 32];      // the VIP returns the word at its byte lane of 128 bits
    endtask

    initial begin
        logic [31:0] status;
        logic [32767:0] word;
        int bad = 0, ddr_bad = 0;
        void'($value$plusargs("DDR=%s", ddr_file));
        void'($value$plusargs("EXPECTED=%s", expected_file));
        void'($value$plusargs("IMAGES=%d", images));
        void'($value$plusargs("LATENCY=%d", latency));
        void'($value$plusargs("REG=%h", reg_base));
        void'($value$plusargs("IN=%h", in_addr));
        void'($value$plusargs("OUT=%h", out_addr));
        $readmemh(expected_file, expected);

        `PS.por_srstb_reset(1'b0);
        `PS.fpga_soft_reset(32'h1);
        #200;
        `PS.por_srstb_reset(1'b1);
        `PS.fpga_soft_reset(32'h0);
        `PS.set_slave_profile("S_AXI_HP0_FPD", latency[1:0]);
        `PS.pre_load_mem_from_file(ddr_file, in_addr, images * 768);      // 32-bit words
        wait (dut.rst === 1'b0);
        repeat (16) @(posedge dut.clk);

        write_reg(32'h30, 32'h1);                   // S2MM_DMACR: run
        write_reg(32'h48, out_addr);                // S2MM_DA
        write_reg(32'h58, images * 32);             // S2MM_LENGTH: start
        write_reg(32'h00, 32'h1);                   // MM2S_DMACR: run
        write_reg(32'h18, in_addr);                 // MM2S_SA
        t_start = cyc;
        write_reg(32'h28, images * 3072);           // MM2S_LENGTH: start
        do begin
            repeat (256) @(posedge dut.clk);
            read_reg(32'h34, status);               // S2MM_DMASR, bit 1: idle (transfer done)
        end while (!status[1] && cyc - t_start < 256 * (images + 64));
        read_reg(32'h04, status);
        $display("MM2S_DMASR %h", status);
        read_reg(32'h34, status);
        $display("S2MM_DMASR %h", status);

        for (int n = 0; n < images; n++) begin
            automatic logic [255:0] sent = {hp_w[2 * n + 1], hp_w[2 * n]};
            if (sent[239:0] !== expected[n]) begin
                bad++;
                $display("image %0d: logits on HP0 %h, want %h", n, sent[239:0], expected[n]);
            end
            `PS.read_mem(out_addr + 32 * n, 32, word);
            if (word[239:0] !== expected[n]) ddr_bad++;
        end
        $display("HP0 write beats %0d; DDR model read-back: %0d of %0d images match", beats, images - ddr_bad, images);
        $display("images %0d outputs %0d bubbles %0d underruns %0d", images, outputs, bubbles, underruns);
        $display("dma_start_to_first_frame %0d cycles, dma_start_to_first_logits %0d cycles", t_first_in - t_start,
                 t_first_out - t_start);
        if (outputs > 1) $display("interval %.1f cycles", real'(t_last_out - t_first_out) / (outputs - 1));
        $display("%s logits written to DDR over HP0: %0d of %0d images match", bad == 0 && outputs == images ? "PASS" : "FAIL", images - bad, images);
        $finish;
    end
endmodule
