// Fills every bank, then requests one window per cycle at every corner position and compares all pixels.
`timescale 1ns / 1ps
module tb_feature_window;
    parameter int A = 4;
    parameter int B = 10;
    parameter int WIDTH = 36;
    localparam int H = 32;
    localparam int W = 32;
    localparam int PER_ROW = (W + B - 1) / B;
    localparam int PER_PAGE = PER_ROW * ((H + A - 1) / A);

    logic clk = 0;
    logic [A*B-1:0] write = 0;
    logic [8:0] write_addr = 0;
    logic [8:0] base = 0;
    logic [WIDTH-1:0] write_data = 0;
    logic signed [6:0] p = 0;
    logic signed [6:0] q = 0;
    logic [A*B*WIDTH-1:0] window;
    int checked = 0, wrong = 0;

    feature_window #(.A(A), .B(B), .WIDTH(WIDTH)) dut (
        .clk_i(clk), .write_i(write), .write_addr_i(write_addr), .write_data_i(write_data),
        .p_i(p), .q_i(q), .base_i(base), .window_o(window));
    always #5 clk = ~clk;

    function automatic logic [WIDTH-1:0] pixel(int g, int y, int x);
        return y < 0 || y >= H || x < 0 || x >= W ? '0 : WIDTH'(32'd2654435 * (g * 1024 + y * 32 + x + 1));
    endfunction

    task automatic compare(int g, int y, int x);
        for (int i = 0; i < A; i++)
            for (int j = 0; j < B; j++) begin
                checked++;
                if (window[(i*B+j)*WIDTH +: WIDTH] !== pixel(g, y + i, x + j)) wrong++;
            end
    endtask

    int at_g [0:4096], at_y [0:4096], at_x [0:4096];
    int n = 0;
    initial begin
        for (int g = 0; g < 2; g++)
            for (int y = 0; y < H; y++)
                for (int x = 0; x < W; x++) begin
                    write = '0;
                    write[(y % A) * B + x % B] = 1;
                    write_addr = 9'(g * PER_PAGE + (y / A) * PER_ROW + x / B);
                    write_data = pixel(g, y, x);
                    @(negedge clk);
                end
        write = '0;
        for (int g = 0; g < 2; g++)
            for (int y = -1; y < H; y++)
                for (int x = -1; x < W; x++) begin
                    at_g[n] = g; at_y[n] = y; at_x[n] = x;
                    n++;
                end
        for (int i = 0; i < n + 5; i++) begin
            if (i >= 5) compare(at_g[i-5], at_y[i-5], at_x[i-5]);
            if (i < n) begin
                base = 9'(at_g[i] * PER_PAGE); p = 7'(at_y[i]); q = 7'(at_x[i]);
            end
            @(negedge clk);
        end
        if (wrong != 0) $fatal(1, "%0d of %0d pixels wrong", wrong, checked);
        $display("PASS pixels=%0d latency=5 windows=%0d", checked, n);
        $finish;
    end
endmodule
