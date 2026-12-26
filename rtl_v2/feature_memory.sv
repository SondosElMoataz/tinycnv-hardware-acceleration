// Feature maps of all layers in BANKS block RAMs. Word a of the linear layout lives in bank a mod BANKS.
//
// Read: the window with corner high * BANKS + low; words_o has the residues corner .. corner + BANKS-1, moved by the per-layer
// OFFSET, seven cycles later. Write: one word per bank and cycle. The zero border of each map is never written and stays at its
// power-up value.
module feature_memory import plan_pkg::*; (
    input  logic                         clk_i,
    input  logic [BANKS-1:0]             write_i,
    input  logic [BANKS*AW-1:0]          write_addr_i,
    input  logic [BANKS*CHANNELS*4-1:0]  write_data_i,
    input  logic [2:0]                   mode_i,
    input  logic [AW-1:0]                high_i,
    input  logic [5:0]                   low_i,
    output logic [BANKS*CHANNELS*4-1:0]  words_o
);
    localparam int W = CHANNELS * 4;
    localparam int HALF = 3;  // rotation stages per register
    logic [5:0] low [1:6];
    always_ff @(posedge clk_i) begin
        low[1] <= low_i;
        for (int i = 2; i <= 6; i++) low[i] <= low[i-1];
    end

    logic [AW-1:0] a [0:BANKS-1], a_mid [0:BANKS-1], a_bank [0:BANKS-1];
    wire [AW-1:0] a_rot [0:6][0:BANKS-1];
    logic [W-1:0] q [0:BANKS-1], word [0:BANKS-1], d_mid [0:BANKS-1], d_out [0:BANKS-1];
    wire [W-1:0] d_rot [0:6][0:BANKS-1];
    for (genvar k = 0; k < BANKS; k++) begin : g_bank
        always_ff @(posedge clk_i) begin
            a[k] <= high_i + OFFSET[(int'(mode_i)*BANKS + k)*AW +: AW] + AW'(int'(low_i) + k >= BANKS);
            a_mid[k] <= a_rot[HALF][k];
            a_bank[k] <= a_rot[6][k];
        end
        // The address of residue k moves to bank low + k, the word moves back. Stage s turns by 2^s modulo BANKS.
        assign a_rot[0][k] = a[k];
        assign d_rot[0][k] = word[k];
        for (genvar s = 0; s < 6; s++) begin : g_turn
            localparam int BY = (1 << s) % BANKS;
            wire [AW-1:0] a_from = s == HALF ? a_mid[(k + BANKS - BY) % BANKS] : a_rot[s][(k + BANKS - BY) % BANKS];
            wire [AW-1:0] a_keep = s == HALF ? a_mid[k] : a_rot[s][k];
            wire [W-1:0] d_from = s == HALF ? d_mid[(k + BY) % BANKS] : d_rot[s][(k + BY) % BANKS];
            wire [W-1:0] d_keep = s == HALF ? d_mid[k] : d_rot[s][k];
            assign a_rot[s+1][k] = (s < HALF ? low[1][s] : low[2][s]) ? a_from : a_keep;
            assign d_rot[s+1][k] = (s < HALF ? low[5][s] : low[6][s]) ? d_from : d_keep;
        end
        (* ram_style = "block" *) logic [W-1:0] mem [0:DEPTH-1];
        initial for (int i = 0; i < DEPTH; i++) mem[i] = '0;
        always_ff @(posedge clk_i) begin
            if (write_i[k]) mem[write_addr_i[k*AW +: AW]] <= write_data_i[k*W +: W];
            q[k] <= mem[a_bank[k]];
            word[k] <= q[k];
            d_mid[k] <= d_rot[HALF][k];
            d_out[k] <= d_rot[6][k];
        end
        assign words_o[k*W +: W] = d_out[k];
    end
endmodule
