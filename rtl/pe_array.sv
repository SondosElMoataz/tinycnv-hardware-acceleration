// A row shares a weight, a column shares an input. FC uses column zero.
module pe_array #(
    parameter int ROWS = 8,
    parameter int COLS = 8,
    parameter int SLOTS = 8,
    parameter int ACC_WIDTH = 18,
    parameter bit ZERO_GATING = 0
) (
    input logic clk_i, rst_ni, clear_i, enable_i, fc_i,
    input logic [ROWS-1:0] row_mask_i,
    input logic [$clog2(SLOTS)-1:0] slot_i,
    input logic [ROWS*4-1:0] weights_i,
    input logic [COLS*8-1:0] inputs_i,
    input logic [$clog2(ROWS)-1:0] row_i,
    input logic [$clog2(COLS)-1:0] col_i,
    output logic signed [ACC_WIDTH-1:0] sum_o
);
    wire signed [ACC_WIDTH-1:0] sums [0:ROWS-1][0:COLS-1];
    for (genvar r = 0; r < ROWS; r++) begin : gen_row
        for (genvar c = 0; c < COLS; c++) begin : gen_col
            localparam int COLUMN = c;
            pe #(.ACC_WIDTH(ACC_WIDTH), .SLOTS(SLOTS), .DIRECT_WEIGHT(1),
                 .ZERO_GATING(ZERO_GATING)) u_pe (
                .clk_i(clk_i), .rst_ni(rst_ni), .clear_i(clear_i),
                .enable_i(enable_i && row_mask_i[r] && (!fc_i || COLUMN == 0)),
                .weight_i(weights_i[4*r +: 4]), .activation_i(inputs_i[8*COLUMN +: 8]),
                .slot_i(slot_i), .psum_o(sums[r][COLUMN]),
                .weight_write_i(1'b0), .read_addr_i(4'b0), .write_addr_i(4'b0)
            );
        end
    end
    assign sum_o = sums[row_i][col_i];
endmodule
