// Each convolution tile covers 8x8 pixels in each of eight output channels.
module address_generator import tinycnv_pkg::*; (
    input layer_t layer_i,
    input logic [2:0] group_i, slot_i,
    input logic [1:0] tile_y_i, tile_x_i,
    input logic [9:0] tap_i,
    input logic [8:0] position_i,
    output logic [13:0] weight_addr_o, index_o,
    output logic [11:0] write_index_o,
    output logic [2:0] write_bank_o,
    output logic [7:0] threshold_addr_o,
    output logic [2:0] row_o, col_o, drain_slot_o,
    output logic [71:0] bank_addr_o,
    output logic [23:0] lane_bank_o,
    output logic [7:0] valid_o
);
    // A skew of 4 separates two four-pixel rows, 2 separates four
    // two-pixel rows. All eight reads hit distinct banks even at x offsets.
    integer size, width_log, channel, ky, kx, out_ch, y, x;
    integer iy, ix, bank, linear;
    logic [2:0] dy, dx;
    always @* begin
        size = 32;
        width_log = 5;
        dy = {position_i[5:4],position_i[1]};
        dx = {position_i[3:2],position_i[0]};
        row_o = layer_i >= FC1 ? position_i[2:0] : position_i[8:6];
        col_o = 0;
        drain_slot_o = 0;
        out_ch = int'({group_i,row_o});
        threshold_addr_o = 0;
        case (layer_i)
            CONV1: begin
                col_o = dx;
                drain_slot_o = dy;
                weight_addr_o = 14'(int'(group_i)*27 + int'(tap_i));
                threshold_addr_o = 8'(out_ch);
            end
            CONV2: begin
                size = 16;
                width_log = 4;
                col_o = {dy[0],dx[1:0]};
                drain_slot_o = {dy[2:1],dx[2]};
                weight_addr_o = 14'(54 + int'(group_i)*144 + int'(tap_i));
                threshold_addr_o = 8'(16 + out_ch);
            end
            CONV3: begin
                size = 8;
                width_log = 3;
                col_o = {dy[1:0],dx[0]};
                drain_slot_o = {dy[2],dx[2:1]};
                weight_addr_o = 14'(630 + int'(group_i)*288 + int'(tap_i));
                threshold_addr_o = 8'(48 + out_ch);
            end
            FC1: begin
                weight_addr_o = 14'(2934 + int'(group_i)*1024 + int'(tap_i));
                threshold_addr_o = 8'(112 + out_ch);
            end
            default: weight_addr_o = 14'(11126 + int'(group_i)*64 + int'(tap_i));
        endcase

        y = int'({tile_y_i,dy});
        x = int'({tile_x_i,dx});
        if (layer_i >= FC1) begin
            index_o = 14'(out_ch);
            write_index_o = 12'(out_ch);
            write_bank_o = row_o;
        end else begin
            index_o = 14'((((out_ch << width_log) + y) << width_log) + x);
            write_index_o = 12'((((out_ch << (width_log-1)) + y/2) << (width_log-1)) + x/2);
            case (layer_i)
                CONV1: write_bank_o = write_index_o[2:0] + {y[1],2'b0};
                CONV2: write_bank_o = write_index_o[2:0] + {y[2:1],1'b0};
                default: write_bank_o = write_index_o[2:0];
            endcase
        end

        channel = int'(tap_i)/9;
        ky = (int'(tap_i)%9)/3 - 1;
        kx = int'(tap_i)%3 - 1;
        bank_addr_o = '0;
        lane_bank_o = '0;
        valid_o = '0;
        for (int c=0; c<8; c++) begin
            iy = int'(tile_y_i)*8 + ky;
            ix = int'(tile_x_i)*8 + kx;
            case (layer_i)
                CONV1: begin iy += int'(slot_i); ix += c; end
                CONV2: begin
                    iy += 2*int'(slot_i[2:1]) + c/4;
                    ix += 4*int'(slot_i[0]) + c%4;
                end
                default: begin
                    iy += 4*int'(slot_i[2]) + c/2;
                    ix += 2*int'(slot_i[1:0]) + c%2;
                end
            endcase
            if (layer_i >= FC1) begin
                linear = int'(tap_i);
                bank = linear % 8;
                valid_o[c] = c == 0;
            end else begin
                linear = (((channel << width_log) + iy) << width_log) + ix;
                case (layer_i)
                    CONV1: bank = ix & 7;
                    CONV2: bank = (ix + (iy << 2)) & 7;
                    default: bank = (ix + (iy << 1)) & 7;
                endcase
                valid_o[c] = iy >= 0 && iy < size && ix >= 0 && ix < size;
            end
            bank_addr_o[9*bank +: 9] = linear[11:3];
            lane_bank_o[3*c +: 3] = bank[2:0];
        end
    end
endmodule
