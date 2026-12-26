// 2 x 2 maximum over the result lines of a tile. Two lines hold the even and the odd pixels of a column pair; rows arrive as
// `columns` such pairs, so the pairs of an even row wait in a small buffer. Fully connected layers pass their first line.
module pooling import plan_pkg::*; (
    input  logic                clk_i,
    input  logic                rst_ni,
    input  logic                valid_i,
    input  logic                fc_i,
    input  logic                odd_i,      // second line of a column pair
    input  logic                row_i,      // odd pixel row
    input  logic [1:0]          column_i,
    input  logic                last_i,
    input  logic [2:0]          mode_i,
    input  logic [PORTS*4-1:0]  code_i,
    output logic                valid_o,    // never in two consecutive cycles
    output logic                last_o,
    output logic [2:0]          mode_o,
    output logic [PORTS*4-1:0]  code_o      // held until the next result
);
    logic valid, last, row, fc;
    logic [1:0] column;
    logic [2:0] mode;
    always_ff @(posedge clk_i) begin
        valid <= rst_ni && valid_i && odd_i;
        {last, row, fc, column, mode} <= {last_i, row_i, fc_i, column_i, mode_i};
        valid_o <= rst_ni && valid && (row || fc);
        last_o <= last;
        mode_o <= mode;
    end
    for (genvar p = 0; p < PORTS; p++) begin : g_port
        wire [3:0] code = code_i[p*4 +: 4];
        logic [3:0] first, pair;
        (* ram_style = "distributed" *) logic [3:0] above [0:3];
        wire [3:0] up = above[column];
        always_ff @(posedge clk_i) begin
            if (valid_i && !odd_i) first <= code;
            pair <= fc_i || first > code ? first : code;
            if (valid && !row) above[column] <= pair;
            if (valid && (row || fc)) code_o[p*4 +: 4] <= !fc && up > pair ? up : pair;
        end
    end
endmodule
