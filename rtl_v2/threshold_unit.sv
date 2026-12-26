// Folded BatchNorm and ReLU of one array port: the number of boundaries at or below the sum, found by binary search. Four compares
// replace fifteen. Entries hold the channels that share the port; boundary k of an entry is written at write_addr_i = {entry, k},
// k = 15 is the invert flag of a channel with a negative slope. Five cycles from sum_i to code_o, one result per cycle.
module threshold_unit (
    input  logic               clk_i,
    input  logic               write_i,
    input  logic [7:0]         write_addr_i,
    input  logic [17:0]        write_data_i,
    input  logic signed [17:0] sum_i,
    input  logic [3:0]         entry_i,
    output logic [3:0]         code_o
);
    // Boundaries by search depth: 7 | 3, 11 | 1, 5, 9, 13 | the even ones.
    (* ram_style = "distributed" *) logic signed [17:0] half [0:15], quarter [0:31], eighth [0:63], last [0:127];
    (* ram_style = "distributed" *) logic invert [0:15];
    wire [3:0] at = write_addr_i[7:4], k = write_addr_i[3:0];
    always_ff @(posedge clk_i) if (write_i) begin
        if (k == 4'd15) invert[at] <= write_data_i[0];
        else if (k == 4'd7) half[at] <= write_data_i;
        else if (k[1:0] == 2'd3) quarter[{at, k[3]}] <= write_data_i;
        else if (k[1:0] == 2'd1) eighth[{at, k[3:2]}] <= write_data_i;
        else last[{at, k[3:1]}] <= write_data_i;
    end

    logic signed [17:0] sum [1:4];
    logic [3:0] entry [1:4];
    logic [3:1] found_1;
    logic [3:2] found_2;
    logic found_3;
    logic flag;
    always_ff @(posedge clk_i) begin
        sum[1] <= sum_i;
        entry[1] <= entry_i;
        for (int i = 2; i <= 4; i++) begin
            sum[i] <= sum[i-1];
            entry[i] <= entry[i-1];
        end
        found_3 <= sum[1] >= half[entry[1]];
        found_2 <= {found_3, sum[2] >= quarter[{entry[2], found_3}]};
        found_1 <= {found_2, sum[3] >= eighth[{entry[3], found_2}]};
        flag <= invert[entry[3]];
        code_o <= {found_1, sum[4] >= last[{entry[4], found_1}]} ^ {4{flag}};
    end
endmodule
