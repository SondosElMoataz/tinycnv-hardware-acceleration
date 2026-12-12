module mac #(
    parameter int ACT_WIDTH    = 4,
    parameter int WEIGHT_WIDTH = 4,
    parameter int ACC_WIDTH    = 32
) (
    input  logic                           clk_i,
    input  logic                           rst_ni,
    input  logic                           clear_i,
    input  logic                           enable_i,
    input  logic        [ACT_WIDTH-1:0]    activation_i,
    input  logic signed [WEIGHT_WIDTH-1:0] weight_i,
    output logic signed [ACC_WIDTH-1:0]    psum_o
);
    localparam int PRODUCT_WIDTH = ACT_WIDTH + WEIGHT_WIDTH;
    logic signed [PRODUCT_WIDTH-1:0] product;

    // Keep the activation positive when interpreting both operands as signed.
    assign product = $signed({1'b0, activation_i}) * weight_i;

    always_ff @(posedge clk_i) begin
        if (!rst_ni || clear_i)
            psum_o <= '0;
        else if (enable_i)
            psum_o <= psum_o + ACC_WIDTH'(product);
    end
endmodule
