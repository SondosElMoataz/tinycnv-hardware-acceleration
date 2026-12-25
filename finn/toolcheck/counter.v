module counter (
    input ap_clk,
    input ap_rst_n,
    output reg [7:0] count
);
  always @(posedge ap_clk) count <= ap_rst_n ? count + 1 : 0;
endmodule
