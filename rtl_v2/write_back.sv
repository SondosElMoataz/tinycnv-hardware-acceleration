// Stores results for the next layer, eight words of four codes per cycle. A pooled line takes two cycles, a fully connected line one.
// In the cycles left over it stores input pixels, two per cycle. The layouts of generate.py put the words of a cycle in different
// banks, so any bank takes at most one. Five cycles from a word to the memory.
module write_back import plan_pkg::*; import system_pkg::*; (
    input  logic                         clk_i,
    input  logic                         rst_ni,
    input  logic                         begin_i,       // before the first line of a layer: go to its first address
    input  logic [1:0]                   begin_mode_i,
    input  logic                         valid_i,
    input  logic                         last_i,
    input  logic [1:0]                   mode_i,        // layer that produced the line
    input  logic [PORTS*4-1:0]           code_i,        // stable for two cycles
    output logic                         done_o,        // the last word of a layer is on its way
    input  logic                         pixel_valid_i,
    output logic                         pixel_ready_o,
    input  logic [47:0]                  pixel_i,       // {B1, G1, R1, B0, G0, R0}
    output logic                         image_o,       // the last pixel pair has been taken
    output logic [BANKS-1:0]             write_o,
    output logic [BANKS*AW-1:0]          addr_o,
    output logic [BANKS*CHANNELS*4-1:0]  data_o
);
    localparam int W = CHANNELS * 4;
    localparam int WRITERS = 8;
    typedef struct packed {
        logic [AW-1:0] high;
        logic [5:0] low;  // below BANKS
    } place_t;
    function automatic place_t advance(place_t from, logic [AW-1:0] high, logic [5:0] low);
        automatic logic [6:0] sum = 7'(from.low) + 7'(low);
        automatic logic wrap = sum >= 7'(BANKS);
        return {AW'(from.high + high + AW'(wrap)), 6'(wrap ? sum - 7'(BANKS) : sum)};
    endfunction

    // --- Result lines ---------------------------------------------------------------------------------
    logic second, last_q;
    logic [1:0] mode_q;
    wire result = valid_i || second;
    wire [1:0] mode = second ? mode_q : mode_i;
    wire fc = mode == 2'd3;
    always_ff @(posedge clk_i) begin
        second <= rst_ni && valid_i && mode_i != 2'd3;
        {last_q, mode_q} <= {last_i, mode_i};
        done_o <= rst_ni && (second ? last_q : valid_i && last_i && mode_i == 2'd3);
    end

    place_t line;
    logic [4:0] count [0:2];
    logic [1:0] level;  // innermost loop that can advance
    logic [2:0] at_end;
    always_comb begin
        for (int i = 0; i < 3; i++) at_end[i] = count[i] == WB_BOUND[(int'(mode)*3 + i)*5 +: 5];
        level = !at_end[0] ? 2'd0 : !at_end[1] ? 2'd1 : 2'd2;
    end
    always_ff @(posedge clk_i)
        if (begin_i) begin
            line <= {WB_BASE_HIGH[int'(begin_mode_i)*AW +: AW], WB_BASE_LOW[int'(begin_mode_i)*6 +: 6]};
            for (int i = 0; i < 3; i++) count[i] <= '0;
        end else if (second || (valid_i && fc)) begin
            line <= advance(line, WB_STEP_HIGH[(int'(mode)*3 + int'(level))*AW +: AW], WB_STEP_LOW[(int'(mode)*3 + int'(level))*6 +: 6]);
            for (int i = 0; i < 3; i++)
                if (i < int'(level)) count[i] <= '0;
                else if (i == int'(level)) count[i] <= count[i] + 5'd1;
        end

    // --- Pixels ---------------------------------------------------------------------------------------
    place_t pixel;
    logic [8:0] pairs;
    assign pixel_ready_o = !result;
    wire take = pixel_valid_i && pixel_ready_o;
    wire row_end = &pairs[3:0];
    always_ff @(posedge clk_i) begin
        image_o <= rst_ni && take && &pairs;
        if (!rst_ni || (take && &pairs)) begin
            pairs <= '0;
            pixel <= {PX_BASE_HIGH, PX_BASE_LOW};
        end else if (take) begin
            pairs <= pairs + 9'd1;
            pixel <= advance(pixel, PX_STEP_HIGH[int'(row_end)*AW +: AW], PX_STEP_LOW[int'(row_end)*6 +: 6]);
        end
    end

    // --- Words and their banks ------------------------------------------------------------------------
    logic [WRITERS-1:0] valid_1, valid_2;
    logic [WRITERS*W-1:0] data_1, data_2, data_3;
    logic [WRITERS*AW-1:0] high_1, high_2, high_3;
    logic [5:0] low_1 [0:WRITERS-1], bank_2 [0:WRITERS-1];
    for (genvar w = 0; w < WRITERS; w++) begin : g_writer
        logic [W-1:0] codes, planes;
        for (genvar i = 0; i < CHANNELS; i++) begin : g_code
            // Channel m sits in cell 4 * (m / 2) + column for convolutions and 2 * (m / 2) for FC1, port m % 2.
            localparam int CONV = ((4 * (w / 4) + i) / 2 * 4 + w % 4) * 2 + i % 2;
            localparam int FC = (4 * w + i) / 2 * 4 + i % 2;
            assign codes[i*4 +: 4] = fc ? code_i[FC*4 +: 4] : second ? code_i[(CONV + 32)*4 +: 4] : code_i[CONV*4 +: 4];
            assign planes[i*4 +: 4] = w < 4 && i < 3 ? pixel_i[(w / 2 % 2) * 24 + (i % 3) * 8 + (w % 2) * 4 +: 4] : 4'd0;
        end
        wire [AW-1:0] px_high = PX_OFF_HIGH[(w % 4)*AW +: AW];
        wire [5:0] px_low = PX_OFF_LOW[(w % 4)*6 +: 6];
        wire [6:0] sum = {1'b0, low_1[w]};
        always_ff @(posedge clk_i) begin
            valid_1[w] <= rst_ni && (result || (take && w < 4));
            data_1[w*W +: W] <= result ? codes : planes;
            high_1[w*AW +: AW] <= result ? line.high + WB_OFF_HIGH[(int'({mode, second})*WRITERS + w)*AW +: AW] : pixel.high + px_high;
            low_1[w] <= result ? line.low + WB_OFF_LOW[(int'({mode, second})*WRITERS + w)*6 +: 6] : pixel.low + px_low;
            valid_2[w] <= rst_ni && valid_1[w];
            data_2[w*W +: W] <= data_1[w*W +: W];
            high_2[w*AW +: AW] <= high_1[w*AW +: AW] + AW'(sum >= 7'(BANKS));
            bank_2[w] <= 6'(sum >= 7'(BANKS) ? sum - 7'(BANKS) : sum);
        end
    end
    always_ff @(posedge clk_i) {data_3, high_3} <= {data_2, high_2};
    for (genvar b = 0; b < BANKS; b++) begin : g_bank
        logic [WRITERS-1:0] hit;
        logic [W-1:0] data;
        logic [AW-1:0] high;
        always_comb begin
            {data, high} = '0;
            for (int w = 0; w < WRITERS; w++) begin
                data |= data_3[w*W +: W] & {W{hit[w]}};
                high |= high_3[w*AW +: AW] & {AW{hit[w]}};
            end
        end
        always_ff @(posedge clk_i) begin
            for (int w = 0; w < WRITERS; w++) hit[w] <= valid_2[w] && bank_2[w] == 6'(b);
            write_o[b] <= |hit;
            addr_o[b*AW +: AW] <= high;
            data_o[b*W +: W] <= data;
        end
    end
endmodule
