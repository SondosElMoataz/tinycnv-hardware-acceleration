// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "start building RTL for best combination setup from results 10, 9, 8 ... yes do it and run vivado on it after you run testbench"
// Feeds every input window of the exported images, one per cycle (with +GAPS=1 also random idle cycles),
// and compares each output position's M sums with the integer reference. Prints PASS or FAIL.
//   Vtb_wired_layer +DIR=<vectors>   (WIRED_TOP, K, M, A, N set at compile time)
module tb_wired_layer #(parameter int K = 144, parameter int M = 32, parameter int A = 4, parameter int OUT = 24,
                        parameter int N = 4096);
    logic clk = 0;
    always #1 clk = ~clk;
    logic [K*A-1:0] windows [N];
    logic [M*OUT-1:0] want [N];
    logic valid_i = 0, valid_o;
    logic [K*A-1:0] a = '0;
    logic [M*OUT-1:0] y;
    `WIRED_TOP dut (.clk_i(clk), .valid_i, .a_i(a), .valid_o, .y_o(y));

    int sent = 0, got = 0, bad = 0, cycle = 0, first = -1, gaps = 0;
    string dir;
    initial begin
        if (!$value$plusargs("DIR=%s", dir)) dir = ".";
        void'($value$plusargs("GAPS=%d", gaps));
        $readmemh({dir, "/windows.hex"}, windows);
        $readmemh({dir, "/expected.hex"}, want);
    end
    always @(posedge clk) begin
        cycle <= cycle + 1;
        if (sent < N && !(gaps != 0 && $urandom_range(3) == 0)) begin
            valid_i <= 1;
            a <= windows[sent];
            sent <= sent + 1;
        end else valid_i <= 0;
        if (valid_o) begin
            if (first < 0) first = cycle;
            if (y !== want[got]) begin
                if (bad < 5) $display("mismatch at position %0d", got);
                bad = bad + 1;
            end
            got = got + 1;
            if (got == N) begin
                if (bad == 0) $display("PASS positions=%0d sums=%0d latency=%0d", N, N * M, first - 1);
                else $display("FAIL %0d of %0d positions", bad, N);
                $finish;
            end
        end
    end
endmodule
