// Registered binary adder tree: one result per cycle, $clog2(N) cycles of latency.
// use_dsp: without it Vivado 2026.2 moves adders behind the DSP cascade into further, unregistered DSPs.
(* use_dsp = "no" *)
module sum_tree #(
    parameter int N = 9,
    parameter int IN_WIDTH = 9,
    parameter int OUT_WIDTH = 18,
    localparam int LEVELS = N > 1 ? $clog2(N) : 0,
    localparam int LEAVES = 1 << LEVELS
) (
    input  logic                        clk_i,
    input  logic [N*IN_WIDTH-1:0]       terms_i,
    output logic signed [OUT_WIDTH-1:0] sum_o
);
    // Node 1 is the root; the children of node k are 2k and 2k+1; the leaves are not registered.
    wire signed [OUT_WIDTH-1:0] node [1:2*LEAVES-1];
    for (genvar i = 0; i < LEAVES; i++) begin : g_leaf
        if (i < N) assign node[LEAVES+i] = OUT_WIDTH'($signed(terms_i[i*IN_WIDTH +: IN_WIDTH]));
        else       assign node[LEAVES+i] = '0;
    end
    for (genvar k = 1; k < LEAVES; k++) begin : g_node
        (* use_dsp = "no" *) logic signed [OUT_WIDTH-1:0] sum_q;
        always_ff @(posedge clk_i) sum_q <= node[2*k] + node[2*k+1];
        assign node[k] = sum_q;
    end
    assign sum_o = node[1];
endmodule
