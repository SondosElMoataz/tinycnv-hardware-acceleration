// One accelerator datapath that runs all five TinyCNV layers with the schedules of plan_pkg: loop control, banked input memory, weight
// memory, operand routing, DSP cells and partial-sum storage. Not included: thresholds, pooling, write-back of results and host I/O.
//
// mode_i must be stable for six cycles before start_i.
//
// Timing: a nest step reads its window; the window is complete HOLD cycles later and stays for HOLD cycles. Tags therefore follow the
// nest by HOLD + FRONT cycles.
module shared_array import plan_pkg::*; #(
    localparam int BLOCKS = (POSITIONS * 4 + 71) / 72
) (
    input  logic                  clk_i,
    input  logic                  start_i,
    input  logic [2:0]            mode_i,
    input  logic [BANKS-1:0]      feature_write_i,
    input  logic [BLOCKS-1:0]     weight_write_i,
    input  logic [9:0]            write_addr_i,
    input  logic [71:0]           write_data_i,
    output logic                  valid_o,
    output logic [PORTS*18-1:0]   sum_o
);
    localparam int SW = $clog2(SLOTS);
    localparam int VALUES = CHUNKS * BANKS * CHANNELS;
    localparam int OPERANDS = CELLS * 2 * LANES;
    localparam int FRONT = 9;  // from a complete read request to the operands at the cells, without HOLD

    // --- Control --------------------------------------------------------------------------------------
    logic start_q, start;
    logic [2:0] mode;
    logic [4:0] hold;
    initial {start_q, start} = '0;
    always_ff @(posedge clk_i) begin
        start_q <= start_i;
        start <= start_q;
        mode <= mode_i;
        hold <= HOLD[int'(mode)*5 +: 5];
    end
    logic active, valid, first, scale, last, window, read;
    logic [4:0] chunk;
    logic [AW-1:0] high;
    logic [5:0] low;
    logic [WW-1:0] word;
    logic [SW-1:0] slot;
    loop_nest u_nest (
        .clk_i(clk_i), .start_i(start), .mode_i(mode), .active_o(active), .valid_o(valid), .first_o(first), .scale_o(scale), .last_o(last),
        .window_o(window), .chunk_o(chunk), .read_o(read), .high_o(high), .low_o(low), .word_o(word), .slot_o(slot));

    // Tags, delayed by HOLD and then step by step.
    localparam int TAG = 5 + WW + SW;
    logic [TAG-1:0] wait_q [0:15];
    logic [TAG-1:0] tag [1:FRONT];
    wire [TAG-1:0] waited = wait_q[4'(hold - 5'd1)];
    initial for (int i = 0; i < 16; i++) wait_q[i] = '0;
    initial for (int i = 1; i <= FRONT; i++) tag[i] = '0;
    always_ff @(posedge clk_i) begin
        wait_q[0] <= {window, valid, first, scale, last, word, slot};
        for (int i = 1; i < 16; i++) wait_q[i] <= wait_q[i-1];
        tag[1] <= waited;
        for (int i = 2; i <= FRONT; i++) tag[i] <= tag[i-1];
    end

    // --- Inputs ---------------------------------------------------------------------------------------
    logic [BANKS*CHANNELS*4-1:0] words;
    feature_store u_features (
        .clk_i(clk_i), .write_i(feature_write_i), .write_addr_i(AW'(write_addr_i)), .write_data_i(write_data_i[CHANNELS*4-1:0]), .mode_i(mode),
        .chunk_i(chunk), .high_i(high), .low_i(low), .words_o(words));
    logic [7:1] read_q;
    logic [4:0] chunk_q [1:7];
    initial read_q = '0;
    logic [VALUES*4-1:0] parts, view;
    always_ff @(posedge clk_i) begin
        read_q <= {read_q[6:1], read};
        chunk_q[1] <= chunk;
        for (int i = 2; i <= 7; i++) chunk_q[i] <= chunk_q[i-1];
        for (int c = 0; c < CHUNKS; c++)
            if (read_q[7] && chunk_q[7] == 5'(c)) parts[c*BANKS*CHANNELS*4 +: BANKS*CHANNELS*4] <= words;
        if (tag[7][TAG-1]) view <= parts;
    end
    logic [1:0] input_mode;
    always_ff @(posedge clk_i) input_mode <= mode[2] ? 2'd3 : mode[1:0];
    logic [OPERANDS*4-1:0] act, weight;
    input_route u_inputs (.clk_i(clk_i), .mode_i(input_mode), .window_i(view), .act_o(act));

    // --- Weights --------------------------------------------------------------------------------------
    // Banked: Conv1 loads the eight clusters once, during the start-up of the input path; other modes load all clusters every cycle.
    logic [WW-1:0] weight_addr;
    logic [7:0] load;
    if (BANKED) begin : g_load
        logic [3:0] step;
        logic [2:0] step_q [0:2];
        logic [2:0] loading;
        initial {step, loading} = {4'd8, 3'b0};
        always_ff @(posedge clk_i) begin
            if (start) step <= '0;
            else if (!step[3]) step <= step + 4'd1;
            step_q[0] <= step[2:0];
            step_q[1] <= step_q[0];
            step_q[2] <= step_q[1];
            loading <= {loading[1:0], !step[3]};
        end
        wire keep = mode == 3'd0;
        assign weight_addr = keep ? W_BASE[WW-1:0] + WW'(step[2:0]) : tag[FRONT-4][SW +: WW];
        for (genvar g = 0; g < 8; g++) begin : g_cluster
            assign load[g] = !keep || (loading[2] && step_q[2] == 3'(g));
        end
    end else begin : g_stream
        assign weight_addr = tag[FRONT-3][SW +: WW];
        assign load = '1;
    end
    logic [POSITIONS*4-1:0] weight_word, weight_word_q;
    weight_store u_weights (
        .clk_i(clk_i), .write_i(weight_write_i), .write_addr_i(WW'(write_addr_i)), .write_data_i(write_data_i), .addr_i(weight_addr), .word_o(weight_word));
    always_ff @(posedge clk_i) weight_word_q <= weight_word;
    weight_route u_weight_route (.clk_i(clk_i), .fc_i(input_mode == 2'd3), .load_i(load), .word_i(weight_word_q), .weight_o(weight));

    // --- Cells ----------------------------------------------------------------------------------------
    localparam int CHAINS = (LANES + CHAIN - 1) / CHAIN;
    localparam int CELL_DELAY = (LANES < CHAIN ? LANES : CHAIN) + 3 + (CHAINS > 1 ? $clog2(CHAINS) : 0);
    localparam int SUM_DELAY = CELL_DELAY + (BANKED ? 4 : 0);  // operands to the write of a partial sum
    wire cell_valid = tag[FRONT][TAG-2], cell_first = tag[FRONT][TAG-3], cell_scale = tag[FRONT][TAG-4], cell_last = tag[FRONT][TAG-5];
    wire [SW-1:0] cell_slot = tag[FRONT][SW-1:0];
    logic [SW-1:0] read_slot;
    logic read_select;
    logic [CELLS*72-1:0] cell_sum;
    for (genvar c = 0; c < CELLS; c++) begin : g_cell
        pe_group #(.STYLE(2), .LANES(LANES), .SLOTS(SLOTS), .CHAIN(CHAIN), .LOCAL(!BANKED)) u_pe (
            .clk_i(clk_i), .valid_i(cell_valid), .first_i(cell_first), .scale_i(cell_scale), .slot_i(cell_slot),
            .weight_i(weight[c*2*LANES*4 +: 2*LANES*4]), .act_i(act[c*2*LANES*4 +: 2*LANES*4]), .read_slot_i(read_slot),
            .valid_o(), .sum_o(cell_sum[c*72 +: 72]));
    end

    // --- Partial sums and results ---------------------------------------------------------------------
    logic [PORTS*18-1:0] result;
    if (BANKED) begin : g_banks
        logic [3:0] tags_q [0:SUM_DELAY-1];
        logic [SW-1:0] slot_q [0:SUM_DELAY-1];
        always_ff @(posedge clk_i) begin
            tags_q[0] <= {1'b0, cell_valid, cell_first, cell_scale};
            slot_q[0] <= cell_slot;
            for (int i = 1; i < SUM_DELAY; i++) begin
                tags_q[i] <= tags_q[i-1];
                slot_q[i] <= slot_q[i-1];
            end
        end
        initial for (int i = 0; i < SUM_DELAY; i++) tags_q[i] = '0;
        wire [2:0] now = tags_q[SUM_DELAY-1][2:0];
        wire [SW-1:0] now_slot = slot_q[SUM_DELAY-1];
        wire apart = input_mode == 2'd0;  // Conv1: every group of three cells has its own sums
        for (genvar g = 0; g < CELLS/12; g++) begin : g_cluster
            for (genvar o = 0; o < 4; o++) begin : g_out
                logic [4*14-1:0] rows;
                logic signed [15:0] all;
                logic [4*18-1:0] sums;
                sum_tree #(.N(4), .IN_WIDTH(14), .OUT_WIDTH(16)) u_all (.clk_i(clk_i), .terms_i(rows), .sum_o(all));
                for (genvar t = 0; t < 4; t++) begin : g_group
                    logic signed [13:0] row, row_q, row_qq;
                    wire [35:0] terms = {cell_sum[((g*12+t*3+2)*4+o)*18 +: 12], cell_sum[((g*12+t*3+1)*4+o)*18 +: 12], cell_sum[((g*12+t*3)*4+o)*18 +: 12]};
                    sum_tree #(.N(3), .IN_WIDTH(12), .OUT_WIDTH(14)) u_rows (.clk_i(clk_i), .terms_i(terms), .sum_o(row));
                    assign rows[t*14 +: 14] = row;
                    always_ff @(posedge clk_i) {row_qq, row_q} <= {row_q, row};
                    if (t == 0) begin : g_deep
                        accumulator #(.SLOTS(SLOTS)) u_bank (
                            .clk_i(clk_i), .valid_i(now[2]), .first_i(now[1]), .scale_i(now[0]), .slot_i(now_slot),
                            .step_i(apart ? 18'(row_qq) : 18'(all)), .read_slot_i(read_slot), .sum_o(sums[17:0]));
                    end else begin : g_shallow  // used by Conv1 only, with one sum per tile
                        accumulator #(.SLOTS(2)) u_bank (
                            .clk_i(clk_i), .valid_i(now[2]), .first_i(now[1]), .scale_i(now[0]), .slot_i(now_slot[SW-1]),
                            .step_i(18'(row_qq)), .read_slot_i(read_slot[SW-1]), .sum_o(sums[t*18 +: 18]));
                    end
                end
                assign result[(g*8 + o)*18 +: 18] = read_select ? sums[36 +: 18] : sums[0 +: 18];
                assign result[(g*8 + 4 + o)*18 +: 18] = read_select ? sums[54 +: 18] : sums[18 +: 18];
            end
        end
    end else begin : g_local
        for (genvar c = 0; c < CELLS; c++) begin : g_read
            assign result[c*2*18 +: 18] = read_select ? cell_sum[c*72+18 +: 18] : cell_sum[c*72 +: 18];
            assign result[(c*2+1)*18 +: 18] = read_select ? cell_sum[c*72+54 +: 18] : cell_sum[c*72+36 +: 18];
        end
    end

    // Read a tile once its last sum is written; the next tile fills the other half of the slots meanwhile.
    logic [SUM_DELAY:0] last_q;
    logic [SUM_DELAY:0] page_q;
    logic reading, page;
    logic [SW-2:0] at_slot;
    logic at_select;
    initial {last_q, reading, valid_o} = '0;
    wire end_select = at_select == 1'(SHARE[int'(mode)*2 +: 2] - 2'd1);
    wire end_slot = 5'(at_slot) == TILE_SLOTS[int'(mode)*5 +: 5] - 5'd1;
    always_ff @(posedge clk_i) begin
        last_q <= (SUM_DELAY+1)'({last_q, cell_last});
        page_q <= (SUM_DELAY+1)'({page_q, cell_slot[SW-1]});
        if (last_q[SUM_DELAY-1]) begin
            reading <= 1'b1;
            page <= page_q[SUM_DELAY-1];
            at_slot <= '0;
            at_select <= 1'b0;
        end else if (reading) begin
            at_select <= end_select ? 1'b0 : 1'b1;
            if (end_select) at_slot <= at_slot + 1'b1;
            if (end_select && end_slot) reading <= 1'b0;
        end
        sum_o <= result;
        valid_o <= reading;
    end
    assign read_slot = {page, at_slot};
    assign read_select = at_select;
endmodule
