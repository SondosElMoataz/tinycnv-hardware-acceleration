// Delays lane l by its position in the DSP chain, so that each product meets the partial sum of the lanes before it.
// All chains end together: a shorter last chain starts later. With ENABLE=0 the operands pass unchanged.
module skew #(
    parameter int LANES = 9,
    parameter int WIDTH = 8,
    parameter int CHAIN = 9,
    parameter bit ENABLE = 1
) (
    input  logic                   clk_i,
    input  logic [LANES*WIDTH-1:0] data_i,
    output logic [LANES*WIDTH-1:0] data_o
);
    localparam int LONGEST = LANES < CHAIN ? LANES : CHAIN;
    for (genvar l = 0; l < LANES; l++) begin : g_lane
        localparam int LEFT = LANES - (l / CHAIN) * CHAIN;
        localparam int LENGTH = LEFT < CHAIN ? LEFT : CHAIN;
        localparam int DELAY = ENABLE ? l % CHAIN + LONGEST - LENGTH : 0;
        if (DELAY == 0) begin : g_pass
            assign data_o[l*WIDTH +: WIDTH] = data_i[l*WIDTH +: WIDTH];
        end else begin : g_delay
            logic [DELAY*WIDTH-1:0] pipe;
            always_ff @(posedge clk_i) pipe <= (DELAY*WIDTH)'({pipe, data_i[l*WIDTH +: WIDTH]});
            assign data_o[l*WIDTH +: WIDTH] = pipe[(DELAY-1)*WIDTH +: WIDTH];
        end
    end
endmodule
