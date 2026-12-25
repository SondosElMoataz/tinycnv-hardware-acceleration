// Binary search against a linear count: random ascending boundaries, both slopes, equal boundaries and the ends of the 18-bit range.
`timescale 1ns / 1ps
module tb_threshold_unit;
    logic clk = 0, write = 0;
    logic [7:0] write_addr;
    logic [17:0] write_data;
    logic signed [17:0] sum;
    logic [3:0] entry, code;
    threshold_unit dut (.clk_i(clk), .write_i(write), .write_addr_i(write_addr), .write_data_i(write_data), .sum_i(sum), .entry_i(entry), .code_o(code));
    always #2 clk = ~clk;
    int bound [0:15][0:14];
    logic invert [0:15];
    logic [3:0] want [0:5];
    int value, count, checked = 0;
    initial begin
        for (int e = 0; e < 16; e++) begin
            invert[e] = e[0];
            value = e == 2 ? -131072 : -100000 + int'($urandom_range(50000));
            for (int k = 0; k < 15; k++) begin
                bound[e][k] = value;
                value += e == 3 ? 0 : int'($urandom_range(e < 8 ? 3 : 12000));
            end
            if (e == 4) bound[e][14] = 131071;
            for (int k = 0; k < 16; k++) begin
                @(negedge clk);
                write = 1;
                write_addr = {4'(e), 4'(k)};
                write_data = k == 15 ? 18'(invert[e]) : 18'(bound[e][k]);
            end
        end
        @(negedge clk) write = 0;
        for (int i = 0; i < 20000; i++) begin
            entry = 4'($urandom);
            value = bound[entry][$urandom_range(14)] + int'($urandom_range(2)) - 1;
            if (i % 50 == 0) value = i % 100 == 0 ? -131072 : 131071;
            value = value < -131072 ? -131072 : value > 131071 ? 131071 : value;
            sum = 18'(value);
            count = 0;
            for (int k = 0; k < 15; k++) if (value >= bound[entry][k]) count++;
            want[0] = 4'(count) ^ {4{invert[entry]}};
            @(negedge clk);
            if (i >= 5) begin
                checked++;
                if (code !== want[4]) $fatal(1, "step %0d: code %0d, expected %0d", i, code, want[4]);
            end
            for (int k = 5; k > 0; k--) want[k] = want[k-1];
        end
        $display("PASS codes=%0d", checked);
        $finish;
    end
endmodule
