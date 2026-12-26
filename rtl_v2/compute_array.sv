// The planned array: loop control, weight memory, operand routing and DSP cells with local partial sums. It reads one input window
// per cycle from feature_memory and returns PORTS sums per result line.
//
// mode_i must be stable for six cycles before start_i. idle_o rises before the last results leave the pipeline.
module compute_array import plan_pkg::*; #(
    localparam int BLOCKS = (POSITIONS * 4 + 71) / 72
) (
    input  logic                         clk_i,
    input  logic                         start_i,
    input  logic [2:0]                   mode_i,
    output logic                         idle_o,
    input  logic [BLOCKS-1:0]            weight_write_i,
    input  logic [WW-1:0]                weight_addr_i,
    input  logic [71:0]                  weight_data_i,
    output logic [2:0]                   mode_o,    // feature_memory: layer, window corner, and the words seven cycles later
    output logic [AW-1:0]                high_o,
    output logic [5:0]                   low_o,
    input  logic [BANKS*CHANNELS*4-1:0]  words_i,
    output logic                         valid_o,
    output logic [PORTS*18-1:0]          sum_o
);
    localparam int SW = $clog2(SLOTS);
    localparam int OPERANDS = CELLS * 2 * LANES;
    localparam int FRONT = 9;   // from a loop step to the operands at the cells

    // --- Control --------------------------------------------------------------------------------------
    logic start_q, start;
    logic [2:0] mode;
    initial {start_q, start} = '0;
    always_ff @(posedge clk_i) begin
        start_q <= start_i;
        start <= start_q;
        mode <= mode_i;
    end
    assign mode_o = mode;
    logic active, valid, first, scale, last;
    logic [WW-1:0] word;
    logic [SW-1:0] slot;
    loop_nest u_nest (
        .clk_i(clk_i), .start_i(start), .mode_i(mode), .active_o(active), .valid_o(valid), .first_o(first), .scale_o(scale), .last_o(last),
        .window_o(), .chunk_o(), .read_o(), .high_o(high_o), .low_o(low_o), .word_o(word), .slot_o(slot));
    assign idle_o = !active;

    typedef struct packed {
        logic valid, first, scale, last;
        logic [WW-1:0] word;
        logic [SW-1:0] slot;
    } step_t;
    step_t step [1:FRONT];
    initial for (int i = 1; i <= FRONT; i++) step[i] = '0;
    always_ff @(posedge clk_i) begin
        step[1] <= {valid, first, scale, last, word, slot}  /* in the order of step_t */;
        for (int i = 2; i <= FRONT; i++) step[i] <= step[i-1];
    end

    // --- Operands -------------------------------------------------------------------------------------
    logic [BANKS*CHANNELS*4-1:0] view;
    logic [1:0] input_mode;
    logic [OPERANDS*4-1:0] act, weight;
    always_ff @(posedge clk_i) begin
        view <= words_i;
        input_mode <= mode[2] ? 2'd3 : mode[1:0];
    end
    input_route u_inputs (.clk_i(clk_i), .mode_i(input_mode), .window_i(view), .act_o(act));
    logic [POSITIONS*4-1:0] weight_word, weight_word_q;
    weight_store u_weights (
        .clk_i(clk_i), .write_i(weight_write_i), .write_addr_i(weight_addr_i), .write_data_i(weight_data_i), .addr_i(step[FRONT-3].word), .word_o(weight_word));
    always_ff @(posedge clk_i) weight_word_q <= weight_word;
    weight_route u_weight_route (.clk_i(clk_i), .fc_i(1'b0), .load_i('1), .word_i(weight_word_q), .weight_o(weight));

    // --- Cells ----------------------------------------------------------------------------------------
    localparam int CHAINS = (LANES + CHAIN - 1) / CHAIN;
    localparam int SUM_DELAY = (LANES < CHAIN ? LANES : CHAIN) + 3 + (CHAINS > 1 ? $clog2(CHAINS) : 0);  // operands to the write of a sum
    logic [SW-1:0] read_slot;
    logic read_select;
    logic [PORTS*18-1:0] result;
    for (genvar c = 0; c < CELLS; c++) begin : g_cell
        logic [71:0] sums;
        pe_group #(.STYLE(2), .LANES(LANES), .SLOTS(SLOTS), .CHAIN(CHAIN)) u_pe (
            .clk_i(clk_i), .valid_i(step[FRONT].valid), .first_i(step[FRONT].first), .scale_i(step[FRONT].scale), .slot_i(step[FRONT].slot),
            .weight_i(weight[c*2*LANES*4 +: 2*LANES*4]), .act_i(act[c*2*LANES*4 +: 2*LANES*4]), .read_slot_i(read_slot), .valid_o(), .sum_o(sums));
        assign result[c*2*18 +: 18] = read_select ? sums[18 +: 18] : sums[0 +: 18];
        assign result[(c*2+1)*18 +: 18] = read_select ? sums[54 +: 18] : sums[36 +: 18];
    end

    // --- Results --------------------------------------------------------------------------------------
    // Read a tile once its last sum is written; the next tile fills the other half of the slots meanwhile.
    logic [SUM_DELAY-1:0] last_q, page_q;
    logic reading, page;
    logic [SW-2:0] at_slot;
    initial {last_q, reading, valid_o} = '0;
    always_ff @(posedge clk_i) begin
        last_q <= SUM_DELAY'({last_q, step[FRONT].last});
        page_q <= SUM_DELAY'({page_q, step[FRONT].slot[SW-1]});
        if (last_q[SUM_DELAY-1]) begin
            reading <= 1'b1;
            page <= page_q[SUM_DELAY-1];
            at_slot <= '0;
            read_select <= 1'b0;
        end else if (reading) begin
            read_select <= !read_select;
            if (read_select) begin
                at_slot <= at_slot + 1'b1;
                if (5'(at_slot) == TILE_SLOTS[int'(mode)*5 +: 5] - 5'd1) reading <= 1'b0;
            end
        end
        sum_o <= result;
        valid_o <= reading;
    end
    assign read_slot = {page, at_slot};
endmodule
