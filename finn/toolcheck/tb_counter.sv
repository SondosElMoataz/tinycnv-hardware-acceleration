`timescale 1ns / 1ps
module tb_counter;
  logic clk = 0, rst_n = 0;
  wire [7:0] count;
  counter dut (.ap_clk(clk), .ap_rst_n(rst_n), .count(count));
  always #5 clk = ~clk;
  initial begin
    #203 rst_n = 1;
    repeat (50) @(posedge clk);
    #1;
    if (count !== 8'd50) $fatal(1, "count is %0d, expected 50", count);
    $display("PASS");
    $finish;
  end
endmodule
