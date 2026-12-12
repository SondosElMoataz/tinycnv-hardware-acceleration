module maxpool #(
    parameter int DATA_WIDTH = 4,
    parameter int NUM_INPUTS = 4
) (
    input  logic [DATA_WIDTH-1:0] data_i [0:NUM_INPUTS-1],
    output logic [DATA_WIDTH-1:0] max_o
);
    always_comb begin
        max_o = data_i[0];
        for (int i = 1; i < NUM_INPUTS; i++)
            if (data_i[i] > max_o)
                max_o = data_i[i];
    end
endmodule
