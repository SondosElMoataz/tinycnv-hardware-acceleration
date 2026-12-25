// Four output-stationary PEs: two weight rows x two activation columns, LANES products per PE and cycle.
//
//   STYLE 0  LUT multipliers and a LUT adder tree
//   STYLE 1  one DSP per lane computes four products; every product is unpacked, then summed in LUTs
//   STYLE 2  as 1, but up to nine lanes are summed in the DSP cascade and unpacked once
//
// Packing: (w0 + w1 * 2^22) * (a0 + a1 * 2^11) holds w0a0, w0a1, w1a0 and w1a1 in 11-bit fields. A negative field
// borrows one from the field above it, which is returned as a carry. A field holds sums within +-1023, so nine
// products of at most 7 * 15 fit (945) and ten do not (1050).
//
// The accumulators are LUTRAM with one read-modify-write port and one read port. The tag (valid, first, slot) travels
// with the data, so a new tile can follow the previous one without a gap.
module pe_group #(
    parameter int STYLE = 2,
    parameter int LANES = 9,
    parameter int SLOTS = 8,
    parameter int CHAIN = 9,
    parameter bit LOCAL = 1,  // 0: no accumulators; sum_o is the registered sum of the lanes
    parameter bit GATE = 0,  // hold the weight operands while every activation they meet is zero
    localparam int SLOT_WIDTH = $clog2(SLOTS)
) (
    input  logic                  clk_i,
    input  logic                  valid_i,
    input  logic                  first_i,   // start a new sum in this slot
    input  logic                  scale_i,   // weigh the sum so far by 16 (high nibble before low nibble)
    input  logic [SLOT_WIDTH-1:0] slot_i,
    input  logic [2*LANES*4-1:0]  weight_i,  // {row 1, row 0}, lane 0 in the low bits; skewed for STYLE 2
    input  logic [2*LANES*4-1:0]  act_i,     // {column 1, column 0}
    input  logic [SLOT_WIDTH-1:0] read_slot_i,
    output logic                  valid_o,   // the slot has been updated
    output logic [4*18-1:0]       sum_o      // {w1a1, w1a0, w0a1, w0a0} of read_slot_i, combinational
);
    localparam int CHAINS = (LANES + CHAIN - 1) / CHAIN;
    localparam int LONGEST = LANES < CHAIN ? LANES : CHAIN;
    localparam int TERMS = STYLE == 2 ? CHAINS : LANES;
    localparam int TERM_WIDTH = STYLE == 2 ? 12 : 9;
    localparam int LEVELS = TERMS > 1 ? $clog2(TERMS) : 0;
    // Cycles from the operands to the terms of the adder tree.
    localparam int FRONT = STYLE == 0 ? 2 : STYLE == 1 ? 5 : LONGEST + 3;
    localparam int DELAY = FRONT + LEVELS;

    logic [4*TERMS*TERM_WIDTH-1:0] terms;  // four outputs, each with TERMS terms

    if (STYLE == 0) begin : g_lut
        for (genvar l = 0; l < LANES; l++) begin : g_lane
            for (genvar o = 0; o < 4; o++) begin : g_out
                logic signed [3:0] w;
                logic [3:0] a;
                (* use_dsp = "no" *) logic signed [8:0] product;
                initial w = '0;  // may be held before the first load
                always_ff @(posedge clk_i) begin
                    a <= act_i[((o % 2) * LANES + l) * 4 +: 4];
                    if (!GATE || act_i[((o % 2) * LANES + l) * 4 +: 4] != 0) w <= weight_i[((o / 2) * LANES + l) * 4 +: 4];
                    product <= w * $signed({1'b0, a});
                end
                assign terms[(o*TERMS + l)*TERM_WIDTH +: TERM_WIDTH] = product;
            end
        end
    end else begin : g_dsp
        logic signed [47:0] result [0:LANES-1];
        for (genvar l = 0; l < LANES; l++) begin : g_lane
            wire [3:0] a0 = act_i[l*4 +: 4], a1 = act_i[(LANES+l)*4 +: 4];
            logic signed [26:0] low, high, packed_weights;
            logic signed [17:0] acts, acts_q;
            (* use_dsp = "yes" *) logic signed [44:0] product;
            (* use_dsp = "yes" *) logic signed [47:0] total;
            initial {low, high} = '0;  // may be held before the first load
            always_ff @(posedge clk_i) begin
                acts <= {3'b0, a1, 7'b0, a0};
                if (!GATE || {a1, a0} != 0) begin
                    low  <= 27'($signed(weight_i[l*4 +: 4]));
                    high <= {weight_i[(LANES+l)*4+3], weight_i[(LANES+l)*4 +: 4], 22'b0};
                end
                packed_weights <= low + high;
                acts_q <= acts;
                product <= packed_weights * acts_q;
            end
            if (STYLE == 2 && l % CHAIN != 0) begin : g_chain
                always_ff @(posedge clk_i) total <= result[l-1] + 48'(product);
            end else begin : g_start
                always_ff @(posedge clk_i) total <= 48'(product);
            end
            assign result[l] = total;
        end
        for (genvar t = 0; t < TERMS; t++) begin : g_unpack
            localparam int LAST = STYLE == 1 ? t : (t + 1) * CHAIN < LANES ? (t + 1) * CHAIN - 1 : LANES - 1;
            for (genvar o = 0; o < 4; o++) begin : g_field
                wire signed [10:0] field = result[LAST][o*11 +: 11];
                wire carry;
                if (o == 0) assign carry = 1'b0;
                else        assign carry = result[LAST][o*11-1];
                wire signed [11:0] value = 12'(field) + 12'($signed({1'b0, carry}));
                if (STYLE == 1) begin : g_reg
                    logic signed [8:0] value_q;
                    always_ff @(posedge clk_i) value_q <= value[8:0];
                    assign terms[(o*TERMS + t)*TERM_WIDTH +: TERM_WIDTH] = value_q;
                end else begin : g_wire
                    assign terms[(o*TERMS + t)*TERM_WIDTH +: TERM_WIDTH] = value;
                end
            end
        end
    end

    logic [DELAY-1:0] valid_q, first_q, scale_q;
    logic [DELAY*SLOT_WIDTH-1:0] slot_q;
    initial valid_q = '0;
    always_ff @(posedge clk_i) begin
        valid_q <= DELAY'({valid_q, valid_i});
        first_q <= DELAY'({first_q, first_i});
        scale_q <= DELAY'({scale_q, scale_i});
        slot_q <= (DELAY*SLOT_WIDTH)'({slot_q, slot_i});
        valid_o <= valid_q[DELAY-1];
    end
    wire [SLOT_WIDTH-1:0] slot = slot_q[(DELAY-1)*SLOT_WIDTH +: SLOT_WIDTH];

    for (genvar o = 0; o < 4; o++) begin : g_acc
        logic signed [17:0] step;
        sum_tree #(.N(TERMS), .IN_WIDTH(TERM_WIDTH), .OUT_WIDTH(18)) u_tree (
            .clk_i(clk_i), .terms_i(terms[o*TERMS*TERM_WIDTH +: TERMS*TERM_WIDTH]), .sum_o(step)
        );
        if (LOCAL) begin : g_local
            accumulator #(.SLOTS(SLOTS)) u_sums (
                .clk_i(clk_i), .valid_i(valid_q[DELAY-1]), .first_i(first_q[DELAY-1]), .scale_i(scale_q[DELAY-1]), .slot_i(slot),
                .step_i(step), .read_slot_i(read_slot_i), .sum_o(sum_o[o*18 +: 18]));
        end else begin : g_out
            assign sum_o[o*18 +: 18] = step;
        end
    end
endmodule
