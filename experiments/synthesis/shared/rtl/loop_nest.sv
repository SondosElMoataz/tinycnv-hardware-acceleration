// Steps through the loops of one layer. Loop bounds and the change of every address per loop level come from plan_pkg, so all
// layers use the same counters. mode_i must be stable for two cycles before start_i.
module loop_nest import plan_pkg::*; (
    input  logic                     clk_i,
    input  logic                     start_i,
    input  logic [2:0]               mode_i,
    output logic                     active_o,
    output logic                     valid_o,    // this step contributes to a sum
    output logic                     first_o,
    output logic                     scale_o,
    output logic                     last_o,     // last step of a tile
    output logic                     window_o,   // first step with a new input window
    output logic [4:0]               chunk_o,    // which part of the window to read
    output logic                     read_o,
    output logic [AW-1:0]            high_o,     // window corner = high * BANKS + low
    output logic [5:0]               low_o,
    output logic [WW-1:0]            word_o,
    output logic [$clog2(SLOTS)-1:0] slot_o
);
    localparam int SW = $clog2(SLOTS);
    logic [7:0] bound [0:LEVELS-1], count [0:LEVELS-1];
    logic [AW-1:0] d_high [0:LEVELS-1];
    logic [5:0] d_low [0:LEVELS-1];
    logic [WW-1:0] d_word [0:LEVELS-1];
    logic [4:0] d_slot [0:LEVELS-1];
    logic [LEVELS-1:0] reduces, in_tile, holds, nibble, skip;
    logic [4:0] chunks;
    always_ff @(posedge clk_i) begin
        for (int i = 0; i < LEVELS; i++) begin
            bound[i] <= BOUND[(int'(mode_i)*LEVELS+i)*8 +: 8];
            d_high[i] <= D_HIGH[(int'(mode_i)*LEVELS+i)*AW +: AW];
            d_low[i] <= D_LOW[(int'(mode_i)*LEVELS+i)*6 +: 6];
            d_word[i] <= D_WEIGHT[(int'(mode_i)*LEVELS+i)*WW +: WW];
            d_slot[i] <= D_SLOT[(int'(mode_i)*LEVELS+i)*5 +: 5];
        end
        reduces <= REDUCES[int'(mode_i)*LEVELS +: LEVELS];
        in_tile <= IN_TILE[int'(mode_i)*LEVELS +: LEVELS];
        holds <= HOLDS[int'(mode_i)*LEVELS +: LEVELS];
        nibble <= NIBBLE[int'(mode_i)*LEVELS +: LEVELS];
        skip <= SKIP[int'(mode_i)*LEVELS +: LEVELS];
        chunks <= CHUNKS_USED[int'(mode_i)*5 +: 5];
    end

    logic [LEVELS-1:0] at_end, at_zero, early;
    for (genvar i = 0; i < LEVELS; i++) begin : g_flag
        assign at_end[i] = count[i] == bound[i];
        assign at_zero[i] = count[i] == 0;
        assign early[i] = count[i] < 8'd2;
    end
    logic [$clog2(LEVELS)-1:0] level;  // innermost loop that can advance
    always_comb begin
        level = '0;
        for (int i = LEVELS - 1; i >= 0; i--) if (!at_end[i]) level = ($clog2(LEVELS))'(i);
    end
    wire [6:0] low_sum = {1'b0, low_o} + {1'b0, d_low[level]};
    wire wrap = low_sum >= 7'(BANKS);
    logic page;
    logic [4:0] slot;
    initial active_o = 1'b0;
    always_ff @(posedge clk_i) begin
        if (start_i) begin
            active_o <= 1'b1;
            page <= 1'b0;
            slot <= '0;
            chunk_o <= '0;
            word_o <= W_BASE[int'(mode_i)*WW +: WW];
            high_o <= BASE_HIGH[int'(mode_i)*AW +: AW];
            low_o <= BASE_LOW[int'(mode_i)*6 +: 6];
            for (int i = 0; i < LEVELS; i++) count[i] <= '0;
        end else if (active_o) begin
            if (&at_end) active_o <= 1'b0;
            for (int i = 0; i < LEVELS; i++)
                if (i < int'(level)) count[i] <= '0;
                else if (i == int'(level)) count[i] <= count[i] + 8'd1;
            low_o <= 6'(wrap ? low_sum - 7'(BANKS) : low_sum);
            high_o <= high_o + d_high[level] + AW'(wrap);
            word_o <= word_o + d_word[level];
            slot <= slot + d_slot[level];
            page <= page ^ last_o;
            chunk_o <= &(at_end | ~holds) ? 5'd0 : chunk_o + 5'd1;
        end
    end
    assign valid_o = active_o && (skip & early) == 0;
    assign first_o = &(at_zero | ~(reduces & in_tile));
    assign scale_o = |(nibble & ~at_zero);
    assign last_o = valid_o && &(at_end | ~in_tile);
    assign window_o = active_o && &(at_zero | ~holds);
    assign read_o = active_o && chunk_o < chunks;
    assign slot_o = {page, (SW-1)'(slot)};
endmodule
