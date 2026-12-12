module tb_postprocess;
    logic signed [31:0] psum;
    logic negative;
    logic signed [31:0] thresholds [0:14];
    logic [3:0] code, pooled;
    logic [3:0] window [0:3];

    activation act (
        .psum_i(psum), .negative_i(negative), .thresholds_i(thresholds),
        .activation_o(code)
    );
    maxpool pool (.data_i(window), .max_o(pooled));

    initial begin
        // Two identical boundaries at zero, then 1 through 13.
        thresholds[0] = 0;
        for (int i = 1; i < 15; i++) thresholds[i] = i - 1;
        negative = 0;
        psum = -1;
        #1 if (code !== 0) $fatal(1, "Below first boundary");
        psum = 0;
        #1 if (code !== 2) $fatal(1, "Equality at repeated thresholds");
        negative = 1;
        for (int i = 0; i < 4; i++) begin
            psum = -i;
            #1 window[i] = code;
        end
        #1 if (pooled !== 5) $fatal(1, "Pool after negative slope");
        psum = 32'sh80000000;
        #1 if (code !== 15) $fatal(1, "Negating minimum accumulator");
        $finish;
    end
endmodule
