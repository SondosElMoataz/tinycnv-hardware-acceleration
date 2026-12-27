// pe_group STYLE 2 without packing: one DSP per product instead of one per four. Everything else is kept the same, so that
// the two can be compared: ports, skewed operands, two operand registers, product and sum registers, cascades of up to CHAIN
// lanes summed on 48 bits, one adder tree over the chains, accumulators and latency.
module pe_group_unpacked #(
    parameter int LANES = 9,
    parameter int SLOTS = 8,
    parameter int CHAIN = 9,
    localparam int SLOT_WIDTH = $clog2(SLOTS)
) (
    input  logic                  clk_i,
    input  logic                  valid_i,
    input  logic                  first_i,
    input  logic                  scale_i,
    input  logic [SLOT_WIDTH-1:0] slot_i,
    input  logic [2*LANES*4-1:0]  weight_i,
    input  logic [2*LANES*4-1:0]  act_i,
    input  logic [SLOT_WIDTH-1:0] read_slot_i,
    output logic                  valid_o,
    output logic [4*18-1:0]       sum_o
);
    localparam int CHAINS = (LANES + CHAIN - 1) / CHAIN;
    localparam int LONGEST = LANES < CHAIN ? LANES : CHAIN;
    localparam int DELAY = LONGEST + 3 + (CHAINS > 1 ? $clog2(CHAINS) : 0);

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

    for (genvar o = 0; o < 4; o++) begin : g_out  // 2 * weight row + activation column
        logic signed [47:0] result [0:LANES-1];
        logic [CHAINS*12-1:0] terms;
        for (genvar l = 0; l < LANES; l++) begin : g_lane
            logic signed [3:0] w, w_q;
            logic signed [4:0] a, a_q;
            (* use_dsp = "yes" *) logic signed [8:0] product;
            (* use_dsp = "yes" *) logic signed [47:0] total;
            always_ff @(posedge clk_i) begin
                w <= weight_i[((o / 2) * LANES + l) * 4 +: 4];
                a <= {1'b0, act_i[((o % 2) * LANES + l) * 4 +: 4]};
                w_q <= w;
                a_q <= a;
                product <= w_q * a_q;
            end
            if (l % CHAIN != 0) begin : g_chain
                always_ff @(posedge clk_i) total <= result[l-1] + 48'(product);
            end else begin : g_start
                always_ff @(posedge clk_i) total <= 48'(product);
            end
            assign result[l] = total;
        end
        for (genvar t = 0; t < CHAINS; t++) begin : g_term
            localparam int LAST = (t + 1) * CHAIN < LANES ? (t + 1) * CHAIN - 1 : LANES - 1;
            assign terms[t*12 +: 12] = result[LAST][11:0];
        end
        logic signed [17:0] step;
        sum_tree #(.N(CHAINS), .IN_WIDTH(12), .OUT_WIDTH(18)) u_tree (.clk_i(clk_i), .terms_i(terms), .sum_o(step));
        accumulator #(.SLOTS(SLOTS)) u_sums (
            .clk_i(clk_i), .valid_i(valid_q[DELAY-1]), .first_i(first_q[DELAY-1]), .scale_i(scale_q[DELAY-1]), .slot_i(slot),
            .step_i(step), .read_slot_i(read_slot_i), .sum_o(sum_o[o*18 +: 18]));
    end
endmodule
