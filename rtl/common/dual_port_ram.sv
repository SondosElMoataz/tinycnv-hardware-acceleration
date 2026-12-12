module dual_port_ram #(
    parameter int DATA_WIDTH = 32,
    parameter int DEPTH = 1024,
    localparam int ADDR_WIDTH = (DEPTH > 1) ? $clog2(DEPTH) : 1
) (
    input  logic                  clk_i,
    input  logic                  write_enable_i,
    input  logic [ADDR_WIDTH-1:0] write_addr_i,
    input  logic [DATA_WIDTH-1:0] write_data_i,
    input  logic                  read_enable_i,
    input  logic [ADDR_WIDTH-1:0] read_addr_i,
    output logic [DATA_WIDTH-1:0] read_data_o
);
    logic [DATA_WIDTH-1:0] words [0:DEPTH-1];

    // Same-address read and write return the previous word.
    always_ff @(posedge clk_i) begin
        if (write_enable_i)
            words[write_addr_i] <= write_data_i;
        if (read_enable_i)
            read_data_o <= words[read_addr_i];
    end
endmodule
