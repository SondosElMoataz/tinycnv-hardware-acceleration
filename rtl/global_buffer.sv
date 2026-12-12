// Two 4096-byte feature pages, striped across eight synchronous RAMs.
module global_buffer (
    input logic clk_i, page_i, read_i,
    input logic [71:0] bank_addr_i,
    input logic [23:0] lane_bank_i,
    input logic [7:0] valid_i,
    input logic write_i, write_page_i,
    input logic [2:0] write_bank_i,
    input logic [8:0] write_addr_i,
    input logic [7:0] data_i,
    output wire [63:0] inputs_o
);
    wire [7:0] bank_data [0:7];
    logic [23:0] route;
    logic [7:0] valid;
    always_ff @(posedge clk_i) begin
        route <= lane_bank_i;
        valid <= valid_i;
    end

    for (genvar i=0; i<8; i++) begin : gen_bank
        localparam logic [2:0] BANK = 3'(i);
        dual_port_ram #(.DATA_WIDTH(8), .DEPTH(1024)) bank (
            .clk_i(clk_i), .read_enable_i(read_i),
            .read_addr_i({page_i,bank_addr_i[9*i +: 9]}),
            .read_data_o(bank_data[i]),
            .write_enable_i(write_i && write_bank_i == BANK),
            .write_addr_i({write_page_i,write_addr_i}), .write_data_i(data_i)
        );
        assign inputs_o[8*i +: 8] = valid[i] ? bank_data[route[3*i +: 3]] : 8'b0;
    end
endmodule
