module tb_folded_activation;
    logic signed [31:0] psum;
    logic negative;
    logic signed [31:0] thresholds [0:14];
    logic [3:0] code;
    integer fd, count, expected, value, total;

    activation dut (
        .psum_i(psum), .negative_i(negative),
        .thresholds_i(thresholds), .activation_o(code)
    );

    initial begin
        fd = $fopen("build/folded_activation.txt", "r");
        if (fd == 0) $fatal(1, "Generate the activation vectors first");
        total = 0;
        for (int ch = 0; ch < 176; ch++) begin
            if ($fscanf(fd, "%d %d", negative, count) != 2 || count <= 0)
                $fatal(1, "Invalid channel header at %0d", ch);
            for (int k = 0; k < 15; k++) begin
                if ($fscanf(fd, "%d", value) != 1)
                    $fatal(1, "Missing threshold");
                thresholds[k] = value;
            end
            repeat (count) begin
                if ($fscanf(fd, "%d %d", psum, expected) != 2 || expected < 0 || expected > 15)
                    $fatal(1, "Missing activation vector");
                #1;
                if (code !== expected[3:0])
                    $fatal(1, "Channel %0d sum %0d expected %0d got %0d", ch, psum, expected, code);
                total++;
            end
        end
        $fclose(fd);
        $display("PASS: %0d activation vectors across 176 channels", total);
        $finish;
    end
endmodule
