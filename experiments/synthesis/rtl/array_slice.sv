// ROWS x COLS output-stationary PEs built from pe_group. Weights are broadcast along rows and activations along columns;
// the chain skew sits once at the array edge. DRAINS outputs per row are read through column multiplexers.
// STYLE 0 to 2 are those of pe_group; 3 is STYLE 2 with one DSP per product (pe_group_unpacked).
// PIPE adds register stages to every broadcast and drain address, so placement can split long wires.
module array_slice #(
    parameter int ROWS = 2,
    parameter int COLS = 2,
    parameter int LANES = 9,
    parameter int SLOTS = 8,
    parameter int STYLE = 2,
    parameter int DRAINS = 1,
    parameter int PIPE = 1,
    parameter bit GATE = 0,
    localparam int SLOT_WIDTH = $clog2(SLOTS),
    localparam int SHARE = COLS / DRAINS,
    localparam int COL_WIDTH = SHARE > 1 ? $clog2(SHARE) : 1,
    localparam int TAG = SLOT_WIDTH + 2
) (
    input  logic                      clk_i,
    input  logic                      valid_i,
    input  logic                      first_i,
    input  logic [SLOT_WIDTH-1:0]     slot_i,
    input  logic [ROWS*LANES*4-1:0]   weight_i,
    input  logic [COLS*LANES*4-1:0]   act_i,
    input  logic [SLOT_WIDTH-1:0]     read_slot_i,
    input  logic [COL_WIDTH-1:0]      read_col_i,
    output logic                      valid_o,
    output logic [ROWS*DRAINS*18-1:0] sum_o
);
    localparam int BUS = TAG + SLOT_WIDTH + COL_WIDTH + (ROWS + COLS) * LANES * 4;
    logic [BUS-1:0] stage [0:PIPE];
    always_ff @(posedge clk_i) stage[0] <= {valid_i, first_i, slot_i, read_slot_i, read_col_i, weight_i, act_i};
    for (genvar i = 1; i <= PIPE; i++) begin : g_pipe
        always_ff @(posedge clk_i) stage[i] <= stage[i-1];
    end
    initial for (int i = 0; i <= PIPE; i++) stage[i] = '0;

    logic valid, first;
    logic [SLOT_WIDTH-1:0] slot, read_slot;
    logic [COL_WIDTH-1:0] read_col;
    logic [ROWS*LANES*4-1:0] weight;
    logic [COLS*LANES*4-1:0] act;
    assign {valid, first, slot, read_slot, read_col, weight, act} = stage[PIPE];

    logic [ROWS*LANES*4-1:0] weight_s;
    logic [COLS*LANES*4-1:0] act_s;
    for (genvar r = 0; r < ROWS; r++) begin : g_weight
        skew #(.LANES(LANES), .WIDTH(4), .ENABLE(STYLE >= 2)) u_skew (
            .clk_i(clk_i), .data_i(weight[r*LANES*4 +: LANES*4]), .data_o(weight_s[r*LANES*4 +: LANES*4]));
    end
    for (genvar c = 0; c < COLS; c++) begin : g_act
        skew #(.LANES(LANES), .WIDTH(4), .ENABLE(STYLE >= 2)) u_skew (
            .clk_i(clk_i), .data_i(act[c*LANES*4 +: LANES*4]), .data_o(act_s[c*LANES*4 +: LANES*4]));
    end

    logic [ROWS*COLS*18-1:0] sums;
    logic [(ROWS/2)*(COLS/2)-1:0] done;
    for (genvar r = 0; r < ROWS/2; r++) begin : g_row
        for (genvar c = 0; c < COLS/2; c++) begin : g_col
            logic [71:0] out;
            if (STYLE == 3) begin : g_unpacked
                pe_group_unpacked #(.LANES(LANES), .SLOTS(SLOTS)) u_pe (
                    .clk_i(clk_i), .valid_i(valid), .first_i(first), .scale_i(1'b0), .slot_i(slot),
                    .weight_i(weight_s[r*2*LANES*4 +: 2*LANES*4]), .act_i(act_s[c*2*LANES*4 +: 2*LANES*4]),
                    .read_slot_i(read_slot), .valid_o(done[r*(COLS/2)+c]), .sum_o(out));
            end else begin : g_group
                pe_group #(.STYLE(STYLE), .LANES(LANES), .SLOTS(SLOTS), .GATE(GATE)) u_pe (
                    .clk_i(clk_i), .valid_i(valid), .first_i(first), .scale_i(1'b0), .slot_i(slot),
                    .weight_i(weight_s[r*2*LANES*4 +: 2*LANES*4]), .act_i(act_s[c*2*LANES*4 +: 2*LANES*4]),
                    .read_slot_i(read_slot), .valid_o(done[r*(COLS/2)+c]), .sum_o(out));
            end
            assign sums[(2*r*COLS + 2*c)*18 +: 36] = out[35:0];
            assign sums[((2*r+1)*COLS + 2*c)*18 +: 36] = out[71:36];
        end
    end
    assign valid_o = done[0];

    for (genvar r = 0; r < ROWS; r++) begin : g_drain
        for (genvar d = 0; d < DRAINS; d++) begin : g_port
            wire [SHARE*18-1:0] choices = sums[(r*COLS + d*SHARE)*18 +: SHARE*18];
            always_ff @(posedge clk_i) sum_o[(r*DRAINS + d)*18 +: 18] <= choices[read_col*18 +: 18];
        end
    end
endmodule
