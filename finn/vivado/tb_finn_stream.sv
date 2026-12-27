// Streams golden CIFAR-10 images through a FINN design and checks every logit.
//
// FRAMES images are sent back to back, repeating the IMAGES packed in in.hex. A PASS line gives,
// per frame, the cycle of its first input and last output transfer. With FRAMES=1 their distance is
// the batch-1 latency; with more frames the spacing of last_out is the initiation interval.
// Works on the stitched RTL and, with NETLIST defined, on the routed functional netlist.
//
//   +DIR=<directory with in.hex and out.hex>  +FRAMES=<n>
//   +PERIOD_PS=<clock of the implementation, if it differs from the build>
//   +DUMP_AFTER=<n> +DUMP_CYCLES=<n>  once this many frames are correct, record all signals in activity.vcd
//
// The simulation stops at the first frame with a wrong logit.
`timescale 1ns / 1ps
`include "stream.vh"

module tb_finn_stream;
  real half_period = `CLOCK_NS / 2.0;
  localparam int MAX_FRAMES = 64;

  logic clk = 0;
  logic rst_n = 0;
  logic [`IN_WIDTH-1:0] in_data = '0;
  logic in_valid = 0;
  wire in_ready;
  wire [`OUT_WIDTH-1:0] out_data;
  wire out_valid;

  logic [`IN_WIDTH-1:0] in_words[0:`IMAGES*`IN_WORDS-1];
  logic [`OUT_WIDTH-1:0] out_words[0:`IMAGES*`OUT_WORDS-1];
  longint first_in[0:MAX_FRAMES-1];
  longint cycle = 0;
  longint last_activity = 0;
  longint timeout = 5_000_000;
  int frames = 1;
  int period_ps;
  int sent = 0;
  int received = 0;
  int errors = 0;
  int next, word, frame;
  string dir = ".";

  finn_design_wrapper dut (
      .ap_clk(clk),
      .ap_rst_n(rst_n),
      .s_axis_0_tdata(in_data),
      .s_axis_0_tvalid(in_valid),
      .s_axis_0_tready(in_ready),
      .m_axis_0_tdata(out_data),
      .m_axis_0_tvalid(out_valid),
      .m_axis_0_tready(1'b1)
  );

  initial begin
    if ($value$plusargs("PERIOD_PS=%d", period_ps)) half_period = period_ps / 2000.0;
    forever #(half_period) clk = ~clk;
  end

  initial begin
    void'($value$plusargs("DIR=%s", dir));
    void'($value$plusargs("FRAMES=%d", frames));
    void'($value$plusargs("TIMEOUT=%d", timeout));
    if (frames < 1 || frames > MAX_FRAMES) $fatal(1, "FRAMES must be 1 to %0d", MAX_FRAMES);
    $readmemh({dir, "/in.hex"}, in_words);
    $readmemh({dir, "/out.hex"}, out_words);
`ifdef NETLIST
    #100;  // global set/reset of glbl.v
`endif
    repeat (20) @(posedge clk);
    #1 rst_n = 1;
  end

  int dump_after, dump_cycles;
  initial if ($value$plusargs("DUMP_AFTER=%d", dump_after) && $value$plusargs("DUMP_CYCLES=%d", dump_cycles)) begin
    wait (received == dump_after * `OUT_WORDS);
    if (errors == 0) begin
      $display("DUMP starts after %0d correct frames", dump_after);
      $dumpfile("activity.vcd");
      $dumpvars(0, dut);
      repeat (dump_cycles) @(posedge clk);
      $dumpoff;
      $display("DUMP ends at cycle %0d, input transfers %0d of %0d", cycle, sent, frames * `IN_WORDS);
    end
  end

  // Inputs change 1 ns after the clock edge, so netlist simulations have hold time.
  always @(posedge clk) begin
    cycle <= cycle + 1;
    if (rst_n) begin
      next = sent;
      if (in_valid && in_ready) begin
        if (sent % `IN_WORDS == 0) first_in[sent/`IN_WORDS] = cycle;
        next = sent + 1;
        last_activity = cycle;
      end
      sent = next;
      in_valid <= #1 (next < frames * `IN_WORDS);
      if (next < frames * `IN_WORDS) in_data <= #1 in_words[next%(`IMAGES*`IN_WORDS)];

      if (out_valid) begin
        word = received % (`IMAGES * `OUT_WORDS);
        frame = received / `OUT_WORDS;
        last_activity = cycle;
        // Padding above OUT_VALID_BITS is not compared.
        if (out_data[`OUT_VALID_BITS-1:0] !== out_words[word][`OUT_VALID_BITS-1:0]) begin
          errors = errors + 1;
          $display("ERROR frame=%0d word=%0d got=%h expected=%h", frame, received % `OUT_WORDS, out_data, out_words[word]);
        end
        received = received + 1;
        if (received % `OUT_WORDS == 0 && errors == 0)
          $display("PASS frame=%0d first_in=%0d last_out=%0d", frame, first_in[frame], cycle);
        if (received % `OUT_WORDS == 0 && errors != 0) $fatal(1, "%0d wrong transfers", errors);
        if (received == frames * `OUT_WORDS) begin
          $display("DONE frames=%0d", frames);
          $finish;
        end
      end
      if (cycle - last_activity > timeout) $fatal(1, "No transfer for %0d cycles", timeout);
    end
  end
endmodule
