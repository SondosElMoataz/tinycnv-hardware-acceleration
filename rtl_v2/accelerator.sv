// TinyCNV accelerator: pixels in, ten integer logits out. Conv1-3, FC1 and FC2 run one after the other on one array of 16 x 8 PEs with
// 36 multipliers each.
//
// Configuration: write the weights and thresholds of config.txt while no image is in progress. They persist over resets.
// Image: 512 pixel pairs in raster order with valid/ready. An image can be sent as soon as the previous one has left Conv1; the
// accelerator starts by itself once it is complete.
// Result: valid_o pulses when logits_o is new; logits_o holds until the next result.
// Reset: synchronous, one cycle or longer. Work in progress is dropped; pixels are accepted again when ready.
module accelerator import plan_pkg::*; import system_pkg::*; #(
    localparam int BLOCKS = (POSITIONS * 4 + 71) / 72
) (
    input  logic          clk_i,
    input  logic          rst_ni,
    input  logic          config_valid_i,
    input  logic          config_threshold_i,  // 1: {port, entry, index}; 0: weight {block, word}
    input  logic [13:0]   config_addr_i,
    input  logic [71:0]   config_data_i,
    input  logic          pixel_valid_i,
    output logic          pixel_ready_o,
    input  logic [47:0]   pixel_i,             // {B1, G1, R1, B0, G0, R0}
    output logic          busy_o,
    output logic          valid_o,
    output logic [159:0]  logits_o             // ten signed 16-bit values, class 0 in the low bits
);
    localparam int SETTLE = 6;   // cycles from a layer change to start
    localparam int DRAIN = 63;   // longer than any result can follow the last loop step

    // --- Configuration --------------------------------------------------------------------------------
    logic config_weight, config_threshold;
    logic [13:0] config_addr;
    logic [71:0] config_data;
    logic [BLOCKS-1:0] weight_write;
    logic [WW-1:0] weight_addr;
    logic [71:0] weight_data;
    logic [PORTS-1:0] threshold_write;
    logic [7:0] threshold_addr;
    logic [17:0] threshold_data;
    always_ff @(posedge clk_i) begin
        config_weight <= rst_ni && config_valid_i && !config_threshold_i;
        config_threshold <= rst_ni && config_valid_i && config_threshold_i;
        config_addr <= config_addr_i;
        config_data <= config_data_i;
        for (int i = 0; i < BLOCKS; i++) weight_write[i] <= config_weight && config_addr[13:7] == 7'(i);
        for (int i = 0; i < PORTS; i++) threshold_write[i] <= config_threshold && config_addr[13:8] == 6'(i);
        weight_addr <= WW'(config_addr[6:0]);
        weight_data <= config_data;
        threshold_addr <= config_addr[7:0];
        threshold_data <= config_data[17:0];
    end

    // --- Layer sequence -------------------------------------------------------------------------------
    logic [2:0] layer;
    logic [8:0] line;
    logic [5:0] wait_count;
    logic running, full, stored, start, image, written, idle, array_valid, draining;
    logic [PORTS*18-1:0] sum;
    wire line_valid = array_valid && running;
    wire line_last = line == LINES[int'(layer)*9 +: 9] - 9'd1;
    wire go = !running && wait_count == 0 && (layer == 0 ? full : stored);
    always_ff @(posedge clk_i) begin
        start <= rst_ni && go;
        if (!rst_ni) begin
            {layer, line, running, full, stored} <= '0;
            wait_count <= 6'(DRAIN);
            draining <= 1'b1;
        end else begin
            if (draining && !idle) wait_count <= 6'(DRAIN);
            else if (wait_count != 0) wait_count <= wait_count - 6'd1;
            else draining <= 1'b0;
            if (go) begin
                running <= 1'b1;
                line <= '0;
            end else if (line_valid) begin
                line <= line + 9'd1;
                if (line_last) begin
                    running <= 1'b0;
                    layer <= layer == 3'd4 ? 3'd0 : layer + 3'd1;
                    wait_count <= 6'(SETTLE);
                end
            end
            if (go) stored <= 1'b0;
            else if (written) stored <= 1'b1;
            if (image) full <= 1'b1;
            else if (line_valid && line_last && layer == 0) full <= 1'b0;
        end
    end
    assign busy_o = running || layer != 0 || draining;

    // --- Array ----------------------------------------------------------------------------------------
    logic [2:0] read_mode;
    logic [AW-1:0] high;
    logic [5:0] low;
    logic [BANKS*CHANNELS*4-1:0] words, write_data;
    logic [BANKS-1:0] write;
    logic [BANKS*AW-1:0] write_addr;
    feature_memory u_features (
        .clk_i(clk_i), .write_i(write), .write_addr_i(write_addr), .write_data_i(write_data), .mode_i(read_mode), .high_i(high), .low_i(low), .words_o(words));
    compute_array u_array (
        .clk_i(clk_i), .start_i(start), .mode_i(layer), .idle_o(idle), .weight_write_i(weight_write), .weight_addr_i(weight_addr), .weight_data_i(weight_data),
        .mode_o(read_mode), .high_o(high), .low_o(low), .words_i(words), .valid_o(array_valid), .sum_o(sum));

    // --- Thresholds and pooling -----------------------------------------------------------------------
    typedef struct packed {
        logic valid, last, fc, odd, row;
        logic [1:0] column;
        logic [2:0] mode;
    } tag_t;
    localparam int THRESHOLD_DELAY = 5;
    tag_t tag [0:THRESHOLD_DELAY];
    assign tag[0] = {line_valid && layer != 3'd4, line_last, layer == 3'd3, line[0], line[ROW_BIT[int'(layer)*2 +: 2]],
                     line[2:1] & COLUMN_MASK[int'(layer)*2 +: 2], layer};  // in the order of tag_t
    for (genvar i = 1; i <= THRESHOLD_DELAY; i++) begin : g_tag
        always_ff @(posedge clk_i)
            if (!rst_ni) tag[i] <= '0;
            else tag[i] <= tag[i-1];
    end
    wire [3:0] entry = ENTRY[int'(layer)*4 +: 4] + 4'(line >> GROUP_SHIFT[int'(layer)*4 +: 4]);
    logic [PORTS*4-1:0] code, pooled;
    for (genvar p = 0; p < PORTS; p++) begin : g_threshold
        threshold_unit u_threshold (
            .clk_i(clk_i), .write_i(threshold_write[p]), .write_addr_i(threshold_addr), .write_data_i(threshold_data), .sum_i(sum[p*18 +: 18]), .entry_i(entry),
            .code_o(code[p*4 +: 4]));
    end
    tag_t now;
    assign now = tag[THRESHOLD_DELAY];
    logic pooled_valid, pooled_last;
    logic [2:0] pooled_mode;
    pooling u_pooling (
        .clk_i(clk_i), .rst_ni(rst_ni), .valid_i(now.valid), .fc_i(now.fc), .odd_i(now.odd), .row_i(now.row), .column_i(now.column), .last_i(now.last),
        .mode_i(now.mode), .code_i(code), .valid_o(pooled_valid), .last_o(pooled_last), .mode_o(pooled_mode), .code_o(pooled));

    // --- Write-back and input -------------------------------------------------------------------------
    logic pixel_ready;
    wire accept = !full && !image && !draining;
    write_back u_write_back (
        .clk_i(clk_i), .rst_ni(rst_ni), .begin_i(start), .begin_mode_i(layer[1:0]), .valid_i(pooled_valid), .last_i(pooled_last), .mode_i(pooled_mode[1:0]),
        .code_i(pooled), .done_o(written), .pixel_valid_i(pixel_valid_i && accept), .pixel_ready_o(pixel_ready), .pixel_i(pixel_i), .image_o(image),
        .write_o(write), .addr_o(write_addr), .data_o(write_data));
    assign pixel_ready_o = pixel_ready && accept;

    // --- Logits ---------------------------------------------------------------------------------------
    always_ff @(posedge clk_i) begin
        valid_o <= rst_ni && line_valid && layer == 3'd4 && line == 0;
        if (line_valid && layer == 3'd4 && line == 0)
            for (int m = 0; m < 10; m++) logits_o[m*16 +: 16] <= sum[(m / 2 * 4 + m % 2)*18 +: 16];
    end
endmodule
