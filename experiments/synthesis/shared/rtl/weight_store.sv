// Weight words of all layers. Two cycles from the address; position p of the word then follows the skew of its cascade lane.
module weight_store import plan_pkg::*; #(
    localparam int BLOCKS = (POSITIONS * 4 + 71) / 72
) (
    input  logic                   clk_i,
    input  logic [BLOCKS-1:0]      write_i,
    input  logic [WW-1:0]          write_addr_i,
    input  logic [71:0]            write_data_i,
    input  logic [WW-1:0]          addr_i,
    output logic [POSITIONS*4-1:0] word_o
);
    logic [BLOCKS*72-1:0] word;
    for (genvar b = 0; b < BLOCKS; b++) begin : g_block
        (* ram_style = "block" *) logic [71:0] mem [0:W_DEPTH-1];
        logic [71:0] q;
        always_ff @(posedge clk_i) begin
            if (write_i[b]) mem[write_addr_i] <= write_data_i;
            q <= mem[addr_i];
            word[b*72 +: 72] <= q;
        end
    end
    for (genvar p = 0; p < POSITIONS; p++) begin : g_skew
        localparam int DELAY = int'(W_SKEW[p*4 +: 4]);
        if (DELAY == 0) begin : g_pass
            assign word_o[p*4 +: 4] = word[p*4 +: 4];
        end else begin : g_delay
            logic [DELAY*4-1:0] pipe;
            always_ff @(posedge clk_i) pipe <= (DELAY*4)'({pipe, word[p*4 +: 4]});
            assign word_o[p*4 +: 4] = pipe[(DELAY-1)*4 +: 4];
        end
    end
endmodule
