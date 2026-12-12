module mac #(
    parameter int ACT_WIDTH    = 4,
    parameter int WEIGHT_WIDTH = 4,
    parameter int ACC_WIDTH    = 32,
    parameter int SLOTS = 1,
    parameter bit ZERO_GATING = 0,
    localparam int SLOT_WIDTH = SLOTS > 1 ? $clog2(SLOTS) : 1
) (
    input  logic                           clk_i,
    input  logic                           rst_ni,
    input  logic                           clear_i,
    input  logic                           enable_i,
    input  logic        [ACT_WIDTH-1:0]    activation_i,
    input  logic signed [WEIGHT_WIDTH-1:0] weight_i,
    output logic signed [ACC_WIDTH-1:0]    psum_o,
    input  logic [SLOT_WIDTH-1:0] slot_i
);
    localparam int PRODUCT_WIDTH = ACT_WIDTH + WEIGHT_WIDTH;
    logic signed [PRODUCT_WIDTH-1:0] product;

    logic signed [ACC_WIDTH-1:0] sums [0:SLOTS-1];
    logic [SLOT_WIDTH-1:0] slot;
    logic signed [WEIGHT_WIDTH-1:0] operand;
    logic skip, update;

    assign slot = SLOTS == 1 ? '0 : slot_i;
    assign psum_o = sums[slot];
    // Isolate the other multiplier operand when an activation is zero.
    assign skip = ZERO_GATING && activation_i == 0;
    assign update = enable_i && !skip;
    assign operand = skip ? '0 : weight_i;
    assign product = $signed({1'b0, activation_i}) * operand;

    always_ff @(posedge clk_i) begin
        if (!rst_ni || clear_i) begin
            for (int i = 0; i < SLOTS; i++)
                sums[i] <= '0;
        end else if (update)
            sums[slot] <= sums[slot] + ACC_WIDTH'(product);
    end
endmodule
