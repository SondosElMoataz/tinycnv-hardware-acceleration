module activation #(
    parameter int ACC_WIDTH = 32,
    parameter int OUT_WIDTH = 4,
    localparam int NUM_THRESHOLDS = (1 << OUT_WIDTH) - 1
) (
    input  logic signed [ACC_WIDTH-1:0] psum_i,
    input  logic                        negative_i,
    input  logic signed [ACC_WIDTH-1:0] thresholds_i [0:NUM_THRESHOLDS-1],
    output logic        [OUT_WIDTH-1:0] activation_o
);
    // Extend before negating so even the most negative sum can be reversed.
    logic signed [ACC_WIDTH:0] oriented;
    always_comb begin
        oriented = (ACC_WIDTH+1)'(psum_i);
        if (negative_i)
            oriented = -oriented;

        activation_o = '0;
        for (int i = 0; i < NUM_THRESHOLDS; i++)
            activation_o = activation_o + OUT_WIDTH'(oriented >= (ACC_WIDTH+1)'(thresholds_i[i]));
    end
endmodule
