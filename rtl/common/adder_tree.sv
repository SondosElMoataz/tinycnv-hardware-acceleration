module adder_tree #(
    parameter int NUM_INPUTS = 4,
    parameter int DATA_WIDTH = 8,
    localparam int SUM_WIDTH = DATA_WIDTH + $clog2(NUM_INPUTS)
) (
    input  logic signed [DATA_WIDTH-1:0] data_i [0:NUM_INPUTS-1],
    output logic signed [SUM_WIDTH-1:0]  sum_o
);
    // A complete binary tree has its root at 1 and children at 2*i and 2*i+1.
    localparam int LEAVES = 1 << $clog2(NUM_INPUTS);
    wire signed [SUM_WIDTH-1:0] node [1:2*LEAVES-1] /* verilator split_var */;

    for (genvar i = 0; i < LEAVES; i++) begin : gen_leaves
        if (i < NUM_INPUTS) begin : gen_input
            assign node[LEAVES+i] = SUM_WIDTH'(data_i[i]);
        end else begin : gen_pad
            assign node[LEAVES+i] = '0;
        end
    end

    for (genvar i = 1; i < LEAVES; i++) begin : gen_add
        assign node[i] = node[2*i] + node[2*i+1];
    end

    assign sum_o = node[1];
endmodule
