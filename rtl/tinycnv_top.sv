module tinycnv_top import tinycnv_pkg::*; #(
    parameter bit ZERO_GATING = 0
) (
    input logic clk_i, rst_ni, start_i,
    input logic load_i,
    input logic [1:0] kind_i,
    input logic [13:0] addr_i,
    input logic [31:0] data_i,
    output logic busy_o, done_o,
    output layer_t layer_o,
    output logic valid_o,
    output logic [13:0] index_o,
    output logic signed [31:0] sum_o,
    output logic [3:0] code_o,
    output logic write_o,
    output logic [11:0] write_index_o,
    output logic [3:0] write_code_o
);
    logic clear, issue, compute, load, pixel_load, fc;
    logic [2:0] group_id, slot, slot_q, drain_slot, row_id, col_id, write_bank;
    logic [1:0] tile_y, tile_x;
    logic [9:0] tap;
    logic [8:0] position;
    logic [13:0] weight_addr;
    logic [7:0] threshold_addr, lane_valid;
    logic [71:0] bank_addr;
    logic [23:0] lane_bank;
    wire [63:0] inputs;
    wire [31:0] weights;
    wire signed [17:0] partial_sum;

    assign load = rst_ni && !busy_o && !done_o && load_i;
    assign pixel_load = load && kind_i == 0 && addr_i < 3072;
    assign fc = layer_o >= FC1;

    controller control (
        .clk_i(clk_i), .rst_ni(rst_ni), .start_i(start_i && !load_i),
        .busy_o(busy_o), .done_o(done_o), .clear_o(clear), .issue_o(issue),
        .drain_o(valid_o), .layer_o(layer_o), .group_o(group_id),
        .slot_o(slot), .tile_y_o(tile_y), .tile_x_o(tile_x),
        .tap_o(tap), .position_o(position)
    );
    address_generator addresses (
        .layer_i(layer_o), .group_i(group_id), .slot_i(slot),
        .tile_y_i(tile_y), .tile_x_i(tile_x), .tap_i(tap), .position_i(position),
        .weight_addr_o(weight_addr), .index_o(index_o), .write_index_o(write_index_o),
        .write_bank_o(write_bank), .threshold_addr_o(threshold_addr),
        .row_o(row_id), .col_o(col_id), .drain_slot_o(drain_slot),
        .bank_addr_o(bank_addr), .lane_bank_o(lane_bank), .valid_o(lane_valid)
    );

    // The registered weight word is reused across all slots of a tile.
    dual_port_ram #(.DATA_WIDTH(32), .DEPTH(11254)) weight_store (
        .clk_i(clk_i), .read_enable_i(issue && slot == 0),
        .read_addr_i(weight_addr), .read_data_o(weights),
        .write_enable_i(load && kind_i == 1 && addr_i < 11254),
        .write_addr_i(addr_i), .write_data_i(data_i)
    );
    global_buffer features (
        .clk_i(clk_i), .page_i(layer_o[0]), .read_i(issue),
        .bank_addr_i(bank_addr), .lane_bank_i(lane_bank), .valid_i(lane_valid),
        .write_i(pixel_load || write_o),
        .write_page_i(pixel_load ? 1'b0 : !layer_o[0]),
        .write_bank_i(pixel_load ? addr_i[2:0] : write_bank),
        .write_addr_i(pixel_load ? addr_i[11:3] : write_index_o[11:3]),
        .data_i(pixel_load ? data_i[7:0] : {4'b0,write_code_o}), .inputs_o(inputs)
    );

    always_ff @(posedge clk_i) begin
        compute <= rst_ni && issue;
        slot_q <= slot;
    end
    pe_array #(.ZERO_GATING(ZERO_GATING)) array_core (
        .clk_i(clk_i), .rst_ni(rst_ni), .clear_i(clear), .enable_i(compute),
        .fc_i(fc), .row_mask_i(layer_o == tinycnv_pkg::FC2 && group_id != 0 ? 8'h03 : 8'hff),
        .slot_i(valid_o ? drain_slot : slot_q), .weights_i(weights),
        .inputs_i(inputs), .row_i(row_id), .col_i(col_id), .sum_o(partial_sum)
    );
    assign sum_o = {{14{partial_sum[17]}},partial_sum};

    // Channel-major records contain fifteen boundaries and a direction flag.
    logic [175:0] negative;
    wire signed [31:0] thresholds [0:14];
    always_ff @(posedge clk_i)
        if (load && kind_i == 2 && addr_i < 2816 && addr_i[3:0] == 15)
            negative[addr_i[11:4]] <= data_i[0];
    for (genvar k=0; k<15; k++) begin : gen_thresholds
        logic signed [31:0] words [0:175];
        always_ff @(posedge clk_i)
            if (load && kind_i == 2 && addr_i < 2816 && addr_i[3:0] == k)
                words[addr_i[11:4]] <= data_i;
        assign thresholds[k] = words[threshold_addr];
    end

    wire [3:0] activated, pooled;
    wire [3:0] window [0:3];
    activation quantize (
        .psum_i(sum_o), .negative_i(negative[threshold_addr]),
        .thresholds_i(thresholds), .activation_o(activated)
    );
    assign code_o = layer_o == FC2 ? 4'b0 : activated;
    for (genvar j=0; j<3; j++) begin : gen_window
        logic [3:0] saved;
        always_ff @(posedge clk_i)
            if (valid_o && !fc && position[1:0] == j) saved <= activated;
        assign window[j] = saved;
    end
    assign window[3] = activated;
    maxpool pool (.data_i(window), .max_o(pooled));
    assign write_o = valid_o && (layer_o == FC1 || (!fc && position[1:0] == 3));
    assign write_code_o = fc ? code_o : pooled;
endmodule
