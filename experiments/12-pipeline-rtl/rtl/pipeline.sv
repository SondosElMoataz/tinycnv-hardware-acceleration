// AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "start building RTL for best combination setup from results 10, 9, 8 ... continue tell finsih I am leaving you alone"
// Stages of tinycnv_pipeline (pipeline_top.sv): schedule and data layout are described there.
// Conv1: 4 output positions of one row per cycle.
module stage_conv1 import net_pkg::*; (
    input  logic         clk_i,
    input  logic [15:0]  cyc_i,
    input  logic [95:0]  pix_i,
    output logic         valid_o,          // pooled row py, pooled columns 2j and 2j+1
    output logic [7:0]   img_o,
    output logic [3:0]   py_o,
    output logic [2:0]   j_o,
    output logic [127:0] codes_o           // column 2j+p, channel c at bits (16p + c) * 4
);
    localparam int OFF = 10;                // row y+1, column 4j+4 has arrived
    logic [95:0] rows [4][8];               // ring of input rows: 8 words of 4 pixels
    always_ff @(posedge clk_i) rows[cyc_i[4:3]][cyc_i[2:0]] <= pix_i;

    wire [15:0] loc = cyc_i - 16'(OFF);
    wire [4:0] y = loc[7:3];
    wire [2:0] j = loc[2:0];
    logic [27*8-1:0] window [4];
    always_comb
        for (int i = 0; i < 4; i++)
            for (int c = 0; c < 3; c++)
                for (int dr = 0; dr < 3; dr++)
                    for (int ds = 0; ds < 3; ds++) begin
                        automatic int r = int'(y) - 1 + dr, x = 4 * int'(j) + i - 1 + ds;
                        window[i][(c*9 + dr*3 + ds)*8 +: 8] = r < 0 || r > 31 || x < 0 || x > 31 ? 8'd0
                            : rows[r[1:0]][x[4:2]][(x[1:0]*3 + c)*8 +: 8];
                    end

    localparam int TW = 16;                 // tag: image, row, word
    logic [12*TW-1:0] tag_q;
    initial tag_q = '1;                 // power-up tags read as frame 255, not image 0
    always @(posedge clk_i) tag_q <= {tag_q[11*TW-1:0], loc[15:8], y, j};
    wire [TW-1:0] t11 = tag_q[10*TW +: TW];  // tag of the cycle 11 cycles ago

    wire [63:0] code [4];                   // position i, channel c at bits 4c
    for (genvar i = 0; i < 4; i++) begin : g_copy
        logic [27*8-1:0] window_q;
        logic [16*24-1:0] sums;
        always_ff @(posedge clk_i) window_q <= window[i];
        wired_conv1 u_layer (.clk_i, .valid_i(1'b1), .a_i(window_q), .valid_o(), .y_o(sums));  // sums at +8
        for (genvar c = 0; c < 16; c++) begin : g_channel
            logic [14:0] above;
            logic [3:0] code_q;
            always_ff @(posedge clk_i) begin
                above <= above_conv1(sums[c*24 +: 24], c);
                code_q <= count(above);                     // at +10
            end
            assign code[i][c*4 +: 4] = code_q;
        end
    end

    logic [127:0] across;                   // maximum of positions 2p, 2p+1 (+11)
    logic [127:0] even [8];                 // pooled columns of the last even row
    always_ff @(posedge clk_i) begin
        for (int p = 0; p < 2; p++)
            for (int c = 0; c < 16; c++)
                across[(16*p + c)*4 +: 4] <= max4(code[2*p][c*4 +: 4], code[2*p+1][c*4 +: 4]);
        valid_o <= 1'b0;
        if (!t11[3]) even[t11[2:0]] <= across;
        else begin
            valid_o <= 1'b1;
            for (int k = 0; k < 32; k++) codes_o[k*4 +: 4] <= max4(even[t11[2:0]][k*4 +: 4], across[k*4 +: 4]);
        end
        {img_o, py_o, j_o} <= {t11[15:8], t11[7:4], t11[2:0]};
    end
endmodule

// Conv2: one output position per cycle.
module stage_conv2 import net_pkg::*; (
    input  logic         clk_i,
    input  logic [15:0]  cyc_i,
    input  logic         valid_i,
    input  logic [3:0]   py_i,
    input  logic [2:0]   j_i,
    input  logic [127:0] codes_i,
    output logic         valid_o,          // pooled position py, px; channel c at bits 4c
    output logic [7:0]   img_o,
    output logic [2:0]   py_o,
    output logic [2:0]   px_o,
    output logic [127:0] codes_o
);
    localparam int OFF = 56;                // Conv1's pooled row y+1 is complete
    logic [127:0] rows [4][8];              // ring of 4 pooled Conv1 rows, 8 words of 2 columns x 16 channels
    always_ff @(posedge clk_i) if (valid_i) rows[py_i[1:0]][j_i] <= codes_i;

    wire [15:0] loc = cyc_i - 16'(OFF);
    wire [3:0] y = loc[7:4], x = loc[3:0];
    logic [144*4-1:0] window;
    always_comb
        for (int c = 0; c < 16; c++)
            for (int dr = 0; dr < 3; dr++)
                for (int ds = 0; ds < 3; ds++) begin
                    automatic int r = int'(y) - 1 + dr, s = int'(x) - 1 + ds;
                    window[(c*9 + dr*3 + ds)*4 +: 4] = r < 0 || r > 15 || s < 0 || s > 15 ? 4'd0
                        : rows[r[1:0]][s[3:1]][(16*s[0] + c)*4 +: 4];
                end

    localparam int TW = 16;
    logic [14*TW-1:0] tag_q;
    initial tag_q = '1;                 // power-up tags read as frame 255, not image 0
    always @(posedge clk_i) tag_q <= {tag_q[13*TW-1:0], loc[15:8], y, x};
    wire [TW-1:0] t13 = tag_q[12*TW +: TW], t14 = tag_q[13*TW +: TW];

    logic [144*4-1:0] window_q;
    logic [32*24-1:0] sums;
    wire [127:0] code;
    always_ff @(posedge clk_i) window_q <= window;
    wired_conv2 u_layer (.clk_i, .valid_i(1'b1), .a_i(window_q), .valid_o(), .y_o(sums));  // sums at +11
    for (genvar c = 0; c < 32; c++) begin : g_channel
        logic [14:0] above;
        logic [3:0] code_q;
        always_ff @(posedge clk_i) begin
            above <= above_conv2(sums[c*24 +: 24], c);
            code_q <= count(above);                         // at +13
        end
        assign code[c*4 +: 4] = code_q;
    end

    logic [127:0] left, across;             // even column; maximum of the column pair (+14)
    logic [127:0] even [8];
    always_ff @(posedge clk_i) begin
        if (!t13[0]) left <= code;
        else for (int c = 0; c < 32; c++) across[c*4 +: 4] <= max4(left[c*4 +: 4], code[c*4 +: 4]);
        valid_o <= 1'b0;
        if (t14[0]) begin
            if (!t14[4]) even[t14[3:1]] <= across;
            else begin
                valid_o <= 1'b1;
                for (int c = 0; c < 32; c++) codes_o[c*4 +: 4] <= max4(even[t14[3:1]][c*4 +: 4], across[c*4 +: 4]);
            end
        end
        {img_o, py_o, px_o} <= {t14[15:8], t14[7:5], t14[3:1]};
    end
endmodule

// Conv3: 32 pe_groups, group g computes channels 2g, 2g+1 at two neighbouring positions, 36 products per PE and cycle
// (4 input channels x 3 x 3). Position pair p = 2q + b is row 2py + b, columns 2px, 2px+1 of pooled position q = 4py + px;
// it takes 8 cycles (input channels 4k .. 4k+3 in cycle k).
module stage_conv3 import net_pkg::*; (
    input  logic         clk_i,
    input  logic [15:0]  cyc_i,
    input  logic         valid_i,
    input  logic [7:0]   img_i,
    input  logic [2:0]   py_i,
    input  logic [2:0]   px_i,
    input  logic [127:0] codes_i,
    output logic         valid_o,          // pooled position q, channel m at bits 4m
    output logic [7:0]   img_o,
    output logic [3:0]   q_o,
    output logic [255:0] codes_o
);
    localparam int OFF = 330;               // Conv2 has written the whole image
    localparam int READ = 32;               // cycles from a pair's first step to its sums
    logic [127:0] map [2][8][8];            // two images; [row][column] holds 32 channels
    always_ff @(posedge clk_i) if (valid_i) map[img_i[0]][py_i][px_i] <= codes_i;

    wire [15:0] loc = cyc_i - 16'(OFF);
    wire [4:0] p = loc[7:3];
    wire [2:0] k = loc[2:0];
    wire [2:0] y = {p[4:3], p[0]};          // 2py + b
    wire [1:0] px = p[2:1];
    logic [3*8*128-1:0] patch, patch_q;     // rows y-1 .. y+1
    always_comb
        for (int dr = 0; dr < 3; dr++)
            for (int s = 0; s < 8; s++) begin
                automatic int r = int'(y) - 1 + dr;
                patch[(dr*8 + s)*128 +: 128] = r < 0 || r > 7 ? '0 : map[loc[8]][r[2:0]][s];
            end

    localparam int TW = 16;                 // tag: image, p, k
    logic [11*TW-1:0] tag_q;
    initial tag_q = '1;                 // power-up tags read as frame 255, not image 0
    always @(posedge clk_i) tag_q <= {tag_q[10*TW-1:0], loc[15:8], p, k};
    wire [TW-1:0] t1 = tag_q[0 +: TW], t2 = tag_q[TW +: TW];   // tag bits: image [15:8], p [7:3], k [2:0]

    // Operands: column b, lane l (channel 4k + l/9, row l%9/3, column l%3) at bits (36b + l) * 4.
    logic [2*36*4-1:0] act, act_q, act_s;
    always_ff @(posedge clk_i) patch_q <= patch;
    always_comb begin
        automatic logic [2:0] kk = t1[2:0];
        automatic logic [1:0] col = t1[5:4];        // px = p[2:1]
        for (int b = 0; b < 2; b++)
            for (int l = 0; l < 36; l++) begin
                automatic int c = 4 * int'(kk) + l / 9, dr = l % 9 / 3, s = 2 * int'(col) + b - 1 + l % 3;
                act[(36*b + l)*4 +: 4] = s < 0 || s > 7 ? 4'd0 : patch_q[(dr*8 + s)*128 + c*4 +: 4];
            end
    end
    always_ff @(posedge clk_i) act_q <= act;   // at +2, with the control of t2
    for (genvar b = 0; b < 2; b++) begin : g_skew
        skew #(.LANES(36), .WIDTH(4), .CHAIN(9)) u_skew (.clk_i, .data_i(act_q[b*144 +: 144]), .data_o(act_s[b*144 +: 144]));
    end

    // Read: pair 2q (slots {q0,0}) and 2q+1 ({q0,1}) are complete READ cycles after pair 2q's first step.
    wire [15:0] rloc = loc - 16'(READ);
    wire [3:0] rq = rloc[7:4];
    wire [3:0] phase = rloc[3:0];
    logic [4*TW-1:0] rtag;
    initial rtag = '1;                 // power-up tags read as frame 255, not image 0
    always @(posedge clk_i) rtag <= {rtag[3*TW-1:0], rloc[15:8], rq, phase};
    wire [TW-1:0] rt4 = rtag[3*TW +: TW];       // tag of the read 4 cycles ago: image [15:8], q [7:4], phase [3:0]

    for (genvar g = 0; g < 32; g++) begin : g_group
        logic [2*36*4-1:0] weight;
        for (genvar r = 0; r < 2; r++) begin : g_row
            for (genvar l = 0; l < 36; l++) begin : g_lane
                // lane l is skewed by l % 9 cycles: its step number is l % 9 cycles older
                wire [2:0] kk = tag_q[(2 + l % 9 - 1)*TW +: 3];
                assign weight[(36*r + l)*4 +: 4] = W3[2*g + r][36*kk + l];
            end
        end
        logic [4*18-1:0] sums;
        pe_group #(.STYLE(2), .LANES(36), .SLOTS(4), .CHAIN(9)) u_pe (
            .clk_i, .valid_i(1'b1), .first_i(t2[2:0] == 3'd0), .scale_i(1'b0), .slot_i(t2[4:3]),
            .weight_i(weight), .act_i(act_s), .read_slot_i({rq[0], phase[0]}), .valid_o(), .sum_o(sums));
        // sums: {w1a1, w1a0, w0a1, w0a0}: o = 2 * row + column
        logic [4*18-1:0] sums_q;
        wire [15:0] code;
        logic [15:0] first;
        logic [7:0] pooled;
        always_ff @(posedge clk_i) sums_q <= sums;          // phase 0: pair 2q, phase 1: pair 2q+1
        for (genvar o = 0; o < 4; o++) begin : g_out
            logic [14:0] above;
            logic [3:0] code_q;
            always_ff @(posedge clk_i) begin
                above <= above_conv3(24'($signed(sums_q[o*18 +: 18])), 2*g + o/2);
                code_q <= count(above);                     // phase 0 at +3, phase 1 at +4
            end
            assign code[o*4 +: 4] = code_q;
        end
        always_ff @(posedge clk_i) begin
            first <= code;
            if (rt4[3:0] == 4'd0)                           // phase 1 codes now, phase 0 codes in `first`
                for (int r = 0; r < 2; r++)
                    pooled[r*4 +: 4] <= max4(max4(first[(2*r)*4 +: 4], first[(2*r+1)*4 +: 4]),
                                             max4(code[(2*r)*4 +: 4], code[(2*r+1)*4 +: 4]));
        end
        assign codes_o[g*8 +: 8] = pooled;
    end
    always_ff @(posedge clk_i) begin
        valid_o <= rt4[3:0] == 4'd0;
        {img_o, q_o} <= {rt4[15:8], rt4[7:4]};
    end
endmodule

// FC1 takes Conv3's 64 codes of pooled position q as 4 per cycle over 16 cycles, 64 neurons x 4 LUT MACs, weights from
// block RAM in that order. FC2 has its weights wired in.
module stage_fc import net_pkg::*; (
    input  logic            clk_i,
    input  logic [15:0]     cyc_i,
    input  logic            valid_i,
    input  logic [3:0]      q_i,
    input  logic [255:0]    codes_i,
    output logic            fc1_valid_o,
    output logic [7:0]      fc1_img_o,
    output logic [255:0]    fc1_codes_o,
    output logic            valid_o,
    output logic [7:0]      img_o,
    output logic [10*24-1:0] logits_o
);
    localparam int OFF = 370;               // Conv3 has written pooled position q
    logic [255:0] inputs [2];
    always_ff @(posedge clk_i) if (valid_i) inputs[q_i[0]] <= codes_i;

    wire [15:0] loc = cyc_i - 16'(OFF);
    wire [7:0] w = loc[7:0];
    (* rom_style = "block" *) logic [1023:0] rom [256];  // word w = 16q + i: neuron n, input j at bits (4n + j) * 4
    initial $readmemh(FC1_ROM, rom);
    logic [1023:0] weights;
    logic [15:0] codes;
    always_ff @(posedge clk_i) begin
        weights <= rom[w];
        codes <= inputs[w[4]][w[3:0]*16 +: 16];   // channels 4i .. 4i+3
    end

    localparam int TW = 16;
    logic [7*TW-1:0] tag_q;
    initial tag_q = '1;                 // power-up tags read as frame 255, not image 0
    always @(posedge clk_i) tag_q <= {tag_q[6*TW-1:0], loc[15:8], w};
    wire [TW-1:0] t3 = tag_q[2*TW +: TW], t4 = tag_q[3*TW +: TW];

    logic [64*18-1:0] acc, total;
    for (genvar n = 0; n < 64; n++) begin : g_neuron
        (* use_dsp = "no" *) logic signed [8:0] product [4];
        (* use_dsp = "no" *) logic signed [10:0] step;
        (* use_dsp = "no" *) logic signed [17:0] sum;
        for (genvar j = 0; j < 4; j++) begin : g_mac
            always_ff @(posedge clk_i)
                product[j] <= $signed(weights[(4*n + j)*4 +: 4]) * $signed({1'b0, codes[j*4 +: 4]});  // +2
        end
        always_ff @(posedge clk_i) begin
            step <= product[0] + product[1] + product[2] + product[3];                                 // +3
            sum <= (t3[7:0] == 8'd0 ? 18'sd0 : sum) + 18'(step);                                // +4
        end
        assign acc[n*18 +: 18] = sum;
    end

    // The last input is added at +4 of w = 255; the next image starts its sums one cycle later.
    logic last;
    logic [7:0] img;
    wire [64*4-1:0] code;
    always_ff @(posedge clk_i) begin
        last <= t4[7:0] == 8'd255;
        if (t4[7:0] == 8'd255) begin
            total <= acc;
            img <= t4[15:8];
        end
    end
    logic last_1, last_2;
    logic [7:0] img_1, img_2;
    for (genvar n = 0; n < 64; n++) begin : g_threshold
        logic [14:0] above;
        logic [3:0] code_q;
        always_ff @(posedge clk_i) begin
            above <= above_fc1(24'($signed(total[n*18 +: 18])), n);
            code_q <= count(above);
        end
        assign code[n*4 +: 4] = code_q;
    end
    always_ff @(posedge clk_i) begin
        {last_1, img_1} <= {last, img};
        {last_2, img_2} <= {last_1, img_1};
    end
    assign fc1_valid_o = last_2;
    assign fc1_img_o = img_2;
    assign fc1_codes_o = code;

    logic [8*8-1:0] img_pipe;
    always_ff @(posedge clk_i) img_pipe <= {img_pipe[7*8-1:0], img_2};
    wired_fc2 u_fc2 (.clk_i, .valid_i(last_2), .a_i(code), .valid_o(valid_o), .y_o(logits_o));
    assign img_o = img_pipe[7*8 +: 8];
endmodule
