module pe #(
    parameter int ACT_WIDTH = 8,
    parameter int WEIGHT_WIDTH = 4,
    parameter int ACC_WIDTH = 32,
    parameter int RF_DEPTH = 16,
    localparam int ADDR_WIDTH = (RF_DEPTH > 1) ? $clog2(RF_DEPTH) : 1
) (
    input  logic                           clk_i,
    input  logic                           rst_ni,
    input  logic                           clear_i,
    input  logic                           enable_i,
    input  logic        [ACT_WIDTH-1:0]    activation_i,
    input  logic signed [WEIGHT_WIDTH-1:0] weight_i,
    input  logic                           weight_write_i,
    input  logic        [ADDR_WIDTH-1:0]   write_addr_i,
    input  logic        [ADDR_WIDTH-1:0]   read_addr_i,
    output logic signed [ACC_WIDTH-1:0]    psum_o
);
    logic signed [WEIGHT_WIDTH-1:0] local_weight;

    register_file #(.DATA_WIDTH(WEIGHT_WIDTH), .DEPTH(RF_DEPTH)) u_weights (
        .clk_i(clk_i),
        .write_enable_i(weight_write_i),
        .write_addr_i(write_addr_i),
        .write_data_i(weight_i),
        .read_addr_i(read_addr_i),
        .read_data_o(local_weight)
    );

    mac #(
        .ACT_WIDTH(ACT_WIDTH), .WEIGHT_WIDTH(WEIGHT_WIDTH), .ACC_WIDTH(ACC_WIDTH)
    ) u_mac (
        .clk_i(clk_i),
        .rst_ni(rst_ni),
        .clear_i(clear_i),
        .enable_i(enable_i),
        .activation_i(activation_i),
        .weight_i(local_weight),
        .psum_o(psum_o)
    );
endmodule
