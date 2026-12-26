// Loads the trained network through the write ports, runs the five layers and compares every partial sum with the exported golden
// values. Prints the cycles of each layer from start_i to the last result.
`timescale 1ns / 1ps
module tb_shared_array;
    import plan_pkg::*;
    localparam int BLOCKS = (POSITIONS * 4 + 71) / 72;
    logic clk = 0, start = 0, valid;
    logic [2:0] mode = 0;
    logic [BANKS-1:0] feature_write = 0;
    logic [BLOCKS-1:0] weight_write = 0;
    logic [9:0] write_addr = 0;
    logic [71:0] write_data = 0;
    logic [PORTS*18-1:0] sum, expected;
    logic [PORTS-1:0] mask;
    shared_array dut (
        .clk_i(clk), .start_i(start), .mode_i(mode), .feature_write_i(feature_write), .weight_write_i(weight_write), .write_addr_i(write_addr),
        .write_data_i(write_data), .valid_o(valid), .sum_o(sum));
    always #5 clk = ~clk;

    string dir, summary;
    int load, answers, count, target, index, status, cycles, results, wrong, checked, total;
    initial begin
        if (!$value$plusargs("DIR=%s", dir)) dir = ".";
        load = $fopen({dir, "/load.txt"}, "r");
        answers = $fopen({dir, "/expected.txt"}, "r");
        if (load == 0 || answers == 0) $fatal(1, "missing vectors in %s", dir);
        status = $fscanf(load, "%d\n", count);
        for (int i = 0; i < count; i++) begin
            status = $fscanf(load, "%d %d %h %h\n", target, index, write_addr, write_data);
            if (status != 4) $fatal(1, "bad load line %0d", i);
            feature_write = '0;
            weight_write = '0;
            if (target == 0) feature_write[index] = 1'b1;
            else weight_write[index] = 1'b1;
            @(negedge clk);
        end
        feature_write = '0;
        weight_write = '0;
        total = 0;
        summary = "";
        for (int m = 0; m < 5; m++) begin
            mode = 3'(m);
            repeat (6) @(negedge clk);
            status = $fscanf(answers, "%d\n", results);
            start = 1;
            cycles = 0;
            wrong = 0;
            checked = 0;
            while (results > 0) begin
                @(negedge clk);
                start = 0;
                cycles++;
                if (cycles > 5000) $fatal(1, "mode %0d: %0d results missing", m, results);
                if (valid) begin
                    status = $fscanf(answers, "%h %h\n", mask, expected);
                    if (status != 2) $fatal(1, "bad answer");
                    for (int p = 0; p < PORTS; p++)
                        if (mask[p]) begin
                            checked++;
                            if (sum[p*18 +: 18] !== expected[p*18 +: 18]) wrong++;
                        end
                    results--;
                end
            end
            $display("layer %0d cycles=%0d sums=%0d wrong=%0d", m, cycles, checked, wrong);
            total += wrong;
            summary = m == 0 ? $sformatf("%0d", cycles) : $sformatf("%s/%0d", summary, cycles);
            repeat (4) @(negedge clk) if (valid) $fatal(1, "mode %0d: extra results", m);
        end
        if (total != 0) $fatal(1, "%0d sums wrong", total);
        $display("PASS cycles=%s", summary);
        $finish;
    end
endmodule
