// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "start building RTL for best combination setup from results 10, 9, 8 ... yes do it and run vivado on it after you run testbench"
// One copy of a convolution layer with its trained weights wired in (experiment 09's const blocks).
// Every cycle it takes one K = C*3*3 input window (unsigned A-bit codes, k = c*9 + r*3 + s) and returns the
// M sums of that output position. Products are constants, so zero weights vanish and +-2^n become shifts.
// Pipeline: input register, product register, then one register per adder level of a balanced tree of
// depth D = clog2(K), the same for every output; latency D + 2 cycles, one window per cycle.
module wired_layer #(
    parameter int K = 144,
    parameter int M = 32,
    parameter int A = 4,
    parameter int OUT = 24,
    parameter logic signed [3:0] W [M][K] = '{default: '{default: '0}}
) (
    input  logic             clk_i,
    input  logic             valid_i,
    input  logic [K*A-1:0]   a_i,
    output logic             valid_o,
    output logic [M*OUT-1:0] y_o
);
    localparam int D = $clog2(K);
    localparam int KP = 1 << D;
    localparam int P = A + 5;  // unsigned A-bit code (A+1 bits signed) x signed 4-bit weight

    logic [K*A-1:0] a_q;
    logic [D+1:0] valid_q;
    always_ff @(posedge clk_i) begin
        a_q <= a_i;
        valid_q <= {valid_q[D:0], valid_i};
    end
    assign valid_o = valid_q[D+1];

    for (genvar l = 0; l <= D; l++) begin : lv
        logic signed [P+l-1:0] s [M][KP >> l];
        for (genvar m = 0; m < M; m++) begin : row
            for (genvar i = 0; i < (KP >> l); i++) begin : node
                if (l == 0 && i < K) begin : product
                    always_ff @(posedge clk_i) s[m][i] <= $signed({1'b0, a_q[i*A +: A]}) * W[m][i];
                end else if (l == 0) begin : pad
                    assign s[m][i] = '0;
                end else begin : add
                    always_ff @(posedge clk_i) s[m][i] <= lv[l-1].s[m][2*i] + lv[l-1].s[m][2*i+1];
                end
            end
        end
    end

    for (genvar m = 0; m < M; m++) begin : out
        assign y_o[m*OUT +: OUT] = OUT'(lv[D].s[m][0]);
    end
endmodule
