// Plays a stimulus file into array_slice without gaps between tiles, reads each finished tile while the next one is
// computed, and compares every partial sum. Also used on the routed netlist (define NETLIST) to record activity.
`timescale 1ns / 1ps
module tb_array_slice;
    parameter int ROWS = 2;
    parameter int COLS = 2;
    parameter int LANES = 9;
    parameter int SLOTS = 8;
    parameter int STYLE = 2;
    parameter int DRAINS = 1;
    parameter int PIPE = 1;
    parameter bit GATE = 0;
    localparam int SW = $clog2(SLOTS);
    localparam int PAGE = SLOTS / 2;
    localparam int SHARE = COLS / DRAINS;
    localparam int CW = SHARE > 1 ? $clog2(SHARE) : 1;

    logic clk = 0;
    logic valid = 0;
    logic first = 0;
    logic valid_o;
    logic [SW-1:0] slot = 0;
    logic [SW-1:0] read_slot = 0;
    logic [CW-1:0] read_col = 0;
    logic [ROWS*LANES*4-1:0] weight = 0;
    logic [COLS*LANES*4-1:0] act = 0;
    logic [ROWS*DRAINS*18-1:0] sum;
    logic [ROWS*DRAINS*18-1:0] expected;

`ifdef NETLIST
    array_slice dut (
`else
    array_slice #(
        .ROWS(ROWS), .COLS(COLS), .LANES(LANES), .SLOTS(SLOTS), .STYLE(STYLE), .DRAINS(DRAINS), .PIPE(PIPE), .GATE(GATE)
    ) dut (
`endif
        .clk_i(clk), .valid_i(valid), .first_i(first), .slot_i(slot), .weight_i(weight), .act_i(act),
        .read_slot_i(read_slot), .read_col_i(read_col), .valid_o(valid_o), .sum_o(sum)
    );

    always #2 clk = ~clk;  // 4 ns, the period of the implementations: recorded activity sets the power

    string dir;
    int stimulus, answers, tiles, steps, status;
    int cycle = 0, updates = 0, first_in = -1, last_in = 0, first_out = -1, checked = 0, wrong = 0;
    logic [PIPE+1:0] asked = 0;  // a read address takes PIPE + 2 clock edges

    always @(posedge clk) begin
        cycle <= cycle + 1;
        if (valid && first_in < 0) first_in <= cycle;
        if (valid) last_in <= cycle;
        if (valid_o === 1'b1) begin
            if (first_out < 0) first_out <= cycle;
            updates <= updates + 1;
        end
    end

    task automatic step(input logic ask);
        asked = (PIPE+2)'({asked, ask});
        @(negedge clk);
        if (asked[PIPE+1]) begin
            if ($fscanf(answers, "%h\n", expected) != 1) $fatal(1, "expected.txt is too short");
            checked++;
            if (sum !== expected) wrong++;
        end
    endtask

    initial begin
        if (!$value$plusargs("DIR=%s", dir)) dir = ".";
        stimulus = $fopen({dir, "/stimulus.txt"}, "r");
        answers = $fopen({dir, "/expected.txt"}, "r");
        if (stimulus == 0 || answers == 0) $fatal(1, "missing vectors in %s", dir);
        status = $fscanf(stimulus, "%d %d\n", tiles, steps);
`ifdef NETLIST
        #200;  // global set/reset of a netlist
`endif
        repeat (4) @(negedge clk);
        fork
            begin
                for (int i = 0; i < tiles * steps; i++) begin
                    status = $fscanf(stimulus, "%b %h %h %h\n", first, slot, weight, act);
                    if (status != 4) $fatal(1, "bad stimulus line %0d", i);
                    valid = 1;
                    @(negedge clk);
                end
                valid = 0;
            end
            begin
                for (int t = 0; t < tiles; t++) begin
                    while (updates < (t + 1) * steps) step(0);
                    for (int s = 0; s < PAGE; s++) begin
                        for (int c = 0; c < SHARE; c++) begin
                            read_slot = SW'((t % 2) * PAGE + s);
                            read_col = CW'(c);
                            step(1);
                        end
                    end
                end
                repeat (PIPE + 2) step(0);
            end
        join
        if (wrong != 0 || checked != tiles * PAGE * SHARE)
            $fatal(1, "%0d of %0d read words wrong, %0d expected", wrong, checked, tiles * PAGE * SHARE);
        // latency: edges from the first operands to the first accumulator update
        $display("PASS sums=%0d latency=%0d input_cycles=%0d operand_steps=%0d", checked * ROWS * DRAINS,
                 first_out - first_in, last_in - first_in + 1, tiles * steps);
        $finish;
    end
endmodule
