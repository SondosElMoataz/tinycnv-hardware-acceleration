// Synchronous FIFO with valid/ready on both sides and a registered output: DEPTH words in memory and up to two in the output stages.
module stream_fifo #(
    parameter int WIDTH = 64,
    parameter int DEPTH = 512,  // power of two
    localparam int PW = $clog2(DEPTH)
) (
    input  logic             clk_i,
    input  logic             rst_ni,
    input  logic             valid_i,
    output logic             ready_o,
    input  logic [WIDTH-1:0] data_i,
    output logic             valid_o,
    input  logic             ready_i,
    output logic [WIDTH-1:0] data_o
);
    logic [WIDTH-1:0] store [0:DEPTH-1];
    logic [WIDTH-1:0] read;
    logic [PW:0] head, tail;  // one extra bit tells full from empty
    logic read_valid;
    wire put = valid_i && ready_o;
    wire move = read_valid && (!valid_o || ready_i);
    wire take = head != tail && (!read_valid || move);
    assign ready_o = (tail - head) != (PW+1)'(DEPTH);
    always_ff @(posedge clk_i) begin
        if (put) store[tail[PW-1:0]] <= data_i;
        if (take) read <= store[head[PW-1:0]];
        if (move) data_o <= read;
        if (!rst_ni) begin
            {head, tail, read_valid, valid_o} <= '0;
        end else begin
            tail <= tail + (PW+1)'(put);
            head <= head + (PW+1)'(take);
            read_valid <= take || (read_valid && !move);
            valid_o <= move || (valid_o && !ready_i);
        end
    end
endmodule
