module register_file #(
    parameter int DATA_WIDTH = 4,
    parameter int DEPTH      = 16,
    localparam int ADDR_WIDTH = (DEPTH > 1) ? $clog2(DEPTH) : 1
) (
    input  logic                  clk_i,
    input  logic                  write_enable_i,
    input  logic [ADDR_WIDTH-1:0] write_addr_i,
    input  logic [DATA_WIDTH-1:0] write_data_i,
    input  logic [ADDR_WIDTH-1:0] read_addr_i,
    output logic [DATA_WIDTH-1:0] read_data_o
);
    logic [DATA_WIDTH-1:0] words [0:DEPTH-1];

    always_ff @(posedge clk_i) begin
        if (write_enable_i)
            words[write_addr_i] <= write_data_i;
    end

    assign read_data_o = words[read_addr_i];
endmodule
