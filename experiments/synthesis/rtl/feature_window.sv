// Banked feature memory that returns any A x B pixel window per cycle, zero outside the H x W feature map.
// Pixel (p, q) lives in bank (p mod A, q mod B). Five cycles of latency, one window per cycle.
// Lower bound for a real design: one window shape and one map size, and a single write port shared by all banks.
module feature_window #(
    parameter int A = 4,
    parameter int B = 10,
    parameter int WIDTH = 36,  // bits per pixel word: 4 x channels read together
    parameter int H = 32,
    parameter int W = 32,
    parameter int DEPTH = 512,
    localparam int ADDR = $clog2(DEPTH),
    localparam int PER_ROW = (W + B - 1) / B,
    localparam int PER_PAGE = PER_ROW * ((H + A - 1) / A)
) (
    input  logic                 clk_i,
    input  logic [A*B-1:0]       write_i,
    input  logic [ADDR-1:0]      write_addr_i,
    input  logic [WIDTH-1:0]     write_data_i,
    input  logic signed [6:0]    p_i,  // top-left corner, from -1
    input  logic signed [6:0]    q_i,
    input  logic [ADDR-1:0]      base_i,
    output logic [A*B*WIDTH-1:0] window_o
);
    // Bank line i of N serves coordinate x0 + ((i - x0) mod N). Tables cover x0 = -1 .. 63.
    logic [ADDR-1:0] base_q, base_qq;
    logic [6:0] p_q, q_q;
    logic [A*ADDR-1:0] row_addr;
    logic [B*ADDR-1:0] col_addr;
    logic [A-1:0] row_ok, row_ok_q;
    logic [B-1:0] col_ok, col_ok_q;
    logic [6:0] row_turn [0:3];
    logic [6:0] col_turn [0:3];
    always_ff @(posedge clk_i) begin
        p_q <= p_i + 7'sd1;
        q_q <= q_i + 7'sd1;
        base_q <= base_i;
        base_qq <= base_q;
        row_turn[0] <= 7'((int'(p_q) + A - 1) % A);
        col_turn[0] <= 7'((int'(q_q) + B - 1) % B);
        for (int i = 1; i < 4; i++) begin
            row_turn[i] <= row_turn[i-1];
            col_turn[i] <= col_turn[i-1];
        end
        row_ok_q <= row_ok;
        col_ok_q <= col_ok;
    end
    for (genvar i = 0; i < A; i++) begin : g_row
        wire [31:0] x = 32'(p_q) + (32'(i) + 32'(2*A) + 32'd1 - 32'(p_q) % A) % A;  // coordinate + 1
        always_ff @(posedge clk_i) begin
            row_ok[i] <= x >= 1 && x <= H;
            row_addr[i*ADDR +: ADDR] <= ADDR'((x - 1) / A * PER_ROW);
        end
    end
    for (genvar i = 0; i < B; i++) begin : g_col
        wire [31:0] x = 32'(q_q) + (32'(i) + 32'(2*B) + 32'd1 - 32'(q_q) % B) % B;
        always_ff @(posedge clk_i) begin
            col_ok[i] <= x >= 1 && x <= W;
            col_addr[i*ADDR +: ADDR] <= ADDR'((x - 1) / B);
        end
    end
    logic [A*B*WIDTH-1:0] banks, turned;
    for (genvar i = 0; i < A; i++) begin : g_bank_row
        for (genvar j = 0; j < B; j++) begin : g_bank
            (* ram_style = "block" *) logic [WIDTH-1:0] mem [0:DEPTH-1];
            logic [WIDTH-1:0] word;
            wire [ADDR-1:0] addr = base_qq + row_addr[i*ADDR +: ADDR] + col_addr[j*ADDR +: ADDR];
            always_ff @(posedge clk_i) begin
                if (write_i[i*B+j]) mem[write_addr_i] <= write_data_i;
                word <= mem[addr];
            end
            assign banks[(i*B+j)*WIDTH +: WIDTH] = row_ok_q[i] && col_ok_q[j] ? word : '0;
        end
    end
    // Rotate columns, then rows, one register stage each.
    for (genvar i = 0; i < A; i++) begin : g_turn_row
        for (genvar j = 0; j < B; j++) begin : g_turn
            wire [31:0] from_col = (32'(j) + 32'(col_turn[1])) % B;
            wire [31:0] from_row = (32'(i) + 32'(row_turn[2])) % A;
            always_ff @(posedge clk_i) begin
                turned[(i*B+j)*WIDTH +: WIDTH] <= banks[(i*B+from_col)*WIDTH +: WIDTH];
                window_o[(i*B+j)*WIDTH +: WIDTH] <= turned[(from_row*B+j)*WIDTH +: WIDTH];
            end
        end
    end
endmodule
