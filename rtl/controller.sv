// Issue a tile, wait for the last synchronous read, then drain in pool order.
module controller import tinycnv_pkg::*; (
    input logic clk_i, rst_ni, start_i,
    output logic busy_o, done_o, clear_o, issue_o, drain_o,
    output layer_t layer_o,
    output logic [2:0] group_o, slot_o,
    output logic [1:0] tile_y_o, tile_x_o,
    output logic [9:0] tap_o,
    output logic [8:0] position_o
);
    typedef enum logic [2:0] {IDLE, CLEAR, ISSUE, FLUSH, DRAIN, FINISH} state_t;
    state_t state;
    logic [9:0] last_tap;
    logic [2:0] last_group;
    logic [1:0] last_tile;
    logic [8:0] last_position;
    logic fc;

    assign fc = layer_o >= FC1;
    assign busy_o = state != IDLE && state != FINISH;
    assign done_o = state == FINISH;
    assign clear_o = state == CLEAR;
    assign issue_o = state == ISSUE;
    assign drain_o = state == DRAIN;

    always_comb begin
        last_group = 7;
        last_tile = 0;
        last_position = 511;
        case (layer_o)
            CONV1: begin last_tap = 26; last_group = 1; last_tile = 3; end
            CONV2: begin last_tap = 143; last_group = 3; last_tile = 1; end
            CONV3: last_tap = 287;
            FC1: begin last_tap = 1023; last_position = 7; end
            default: begin
                last_tap = 63;
                last_group = 1;
                last_position = group_o == 0 ? 7 : 1;
            end
        endcase
    end

    always_ff @(posedge clk_i) begin
        if (!rst_ni || state == FINISH) begin
            state <= IDLE;
            layer_o <= CONV1;
            group_o <= 0;
            tile_y_o <= 0;
            tile_x_o <= 0;
            slot_o <= 0;
            tap_o <= 0;
            position_o <= 0;
        end else case (state)
            IDLE: if (start_i) state <= CLEAR;
            CLEAR: state <= ISSUE;
            ISSUE: begin
                if (fc || slot_o == 7) begin
                    slot_o <= 0;
                    if (tap_o == last_tap) begin
                        tap_o <= 0;
                        state <= FLUSH;
                    end else tap_o <= tap_o + 1'b1;
                end else slot_o <= slot_o + 1'b1;
            end
            FLUSH: state <= DRAIN;
            DRAIN: begin
                if (position_o != last_position) position_o <= position_o + 1'b1;
                else begin
                    position_o <= 0;
                    state <= CLEAR;
                    if (tile_x_o != last_tile) tile_x_o <= tile_x_o + 1'b1;
                    else begin
                        tile_x_o <= 0;
                        if (tile_y_o != last_tile) tile_y_o <= tile_y_o + 1'b1;
                        else begin
                            tile_y_o <= 0;
                            if (group_o != last_group) group_o <= group_o + 1'b1;
                            else begin
                                group_o <= 0;
                                case (layer_o)
                                    CONV1: layer_o <= CONV2;
                                    CONV2: layer_o <= CONV3;
                                    CONV3: layer_o <= FC1;
                                    FC1: layer_o <= FC2;
                                    default: state <= FINISH;
                                endcase
                            end
                        end
                    end
                end
            end
            default: state <= IDLE;
        endcase
    end
endmodule
