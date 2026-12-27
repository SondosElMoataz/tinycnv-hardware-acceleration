// Between the streams of the AXI DMA and the accelerator, whose ports it matches one to one.
//
// Input, 64-bit beats: packets of one header and its payload, any number per DMA transfer.
//   header   [1:0] kind, [2] last packet of the batch, [3] serial, [63:32] count
//   kind 1   count configuration words of two beats: data[63:0], then {threshold, address[13:0], data[71:64]} in the low 23 bits
//   kind 2   count images of 512 beats: one pixel pair in the low 48 bits
// Output, 32-bit beats: eight per image, in order: logits (5), image number, input-starved cycles, cycle counter. tlast ends the batch.
//
// An image is admitted only if its result has a place in the output buffer, so a stalled output never loses one. Without `serial` the
// next image is loaded while the current one is computed; with it, only after the result of the current one (ablation).
// Configuration waits until the accelerator is empty.
module stream_adapter #(
    parameter int INPUT_DEPTH = 512,  // one image
    parameter int RESULTS = 8,        // images between admission and the DMA; power of two
    localparam int RW = $clog2(RESULTS)
) (
    input  logic         clk_i,
    input  logic         rst_ni,
    input  logic         in_valid_i,
    output logic         in_ready_o,
    input  logic [63:0]  in_data_i,
    output logic         out_valid_o,
    input  logic         out_ready_i,
    output logic [31:0]  out_data_o,
    output logic         out_last_o,
    output logic         error_o,      // a header of unknown kind; holds until reset
    // Accelerator
    output logic         config_valid_o,
    output logic         config_threshold_o,
    output logic [13:0]  config_addr_o,
    output logic [71:0]  config_data_o,
    output logic         pixel_valid_o,
    input  logic         pixel_ready_i,
    output logic [47:0]  pixel_o,
    input  logic         busy_i,
    input  logic         result_i,
    input  logic [159:0] logits_i
);
    typedef enum logic [1:0] {HEADER, CONFIG, IMAGES, FAILED} state_t;
    state_t state;

    // --- Input buffer and packets ---------------------------------------------------------------------
    logic beat_valid, beat_ready;
    logic [63:0] beat;
    stream_fifo #(.WIDTH(64), .DEPTH(INPUT_DEPTH)) u_input (
        .clk_i(clk_i), .rst_ni(rst_ni), .valid_i(in_valid_i), .ready_o(in_ready_o), .data_i(in_data_i), .valid_o(beat_valid), .ready_i(beat_ready), .data_o(beat));

    logic final_packet, serial, second, empty, admit;
    logic [31:0] left;
    logic [8:0] pair;
    logic spare_valid;                    // the pixel register below has a free place
    logic [RW:0] computing, outstanding;  // images without a result; images whose result has not left
    wire pixel_place = !spare_valid;
    wire take = beat_valid && beat_ready;
    wire first_pair = state == IMAGES && take && pair == 0;
    wire last_pair = state == IMAGES && take && &pair;
    always_comb
        case (state)
            HEADER:  beat_ready = 1'b1;
            CONFIG:  beat_ready = empty;
            IMAGES:  beat_ready = pixel_place && (pair != 0 || admit);
            default: beat_ready = 1'b0;
        endcase
    assign error_o = state == FAILED;
    always_ff @(posedge clk_i) begin
        // Registered: images are at least 512 cycles apart, and two cycles separate the last pixel from a configuration beat.
        empty <= computing == 0 && !busy_i;
        admit <= outstanding < (RW+1)'(RESULTS) && (!serial || computing == 0);
        config_valid_o <= rst_ni && state == CONFIG && take && second;
        if (state == CONFIG && take) begin
            if (!second) config_data_o[63:0] <= beat;
            else {config_threshold_o, config_addr_o, config_data_o[71:64]} <= beat[22:0];
        end
        if (!rst_ni) begin
            state <= HEADER;
            {pair, second} <= '0;
        end else if (take)
            case (state)
                HEADER: begin
                    {serial, final_packet} <= beat[3:2];
                    left <= beat[63:32];
                    if (beat[1:0] != 2'd1 && beat[1:0] != 2'd2) state <= FAILED;
                    else if (beat[63:32] != 0) state <= beat[1:0] == 2'd1 ? CONFIG : IMAGES;
                end
                CONFIG: begin
                    second <= !second;
                    if (second) left <= left - 32'd1;
                    if (second && left == 32'd1) state <= HEADER;
                end
                default: begin
                    pair <= pair + 9'd1;
                    if (last_pair) left <= left - 32'd1;
                    if (last_pair && left == 32'd1) state <= HEADER;
                end
            endcase
    end

    // --- Pixels: two places, so that the accelerator's ready ends here ----------------------------------
    logic [47:0] spare;
    wire pixel_new = state == IMAGES && take;
    always_ff @(posedge clk_i) begin
        if (pixel_ready_i || !pixel_valid_o) pixel_o <= spare_valid ? spare : beat[47:0];
        if (pixel_place) spare <= beat[47:0];
        if (!rst_ni) {pixel_valid_o, spare_valid} <= '0;
        else if (pixel_ready_i || !pixel_valid_o) begin
            pixel_valid_o <= spare_valid || pixel_new;
            spare_valid <= 1'b0;
        end else if (pixel_new) spare_valid <= 1'b1;
    end

    // --- Results --------------------------------------------------------------------------------------
    logic [RESULTS-1:0] ends_batch;  // one flag per image being computed
    logic [RW-1:0] entered, left_core;
    logic [31:0] cycle, starved, number;
    logic [255:0] record;
    logic [3:0] words;               // of the record that are still to be stored
    logic record_last;
    wire sent = out_valid_o && out_ready_i;
    logic [2:0] sent_words;
    always_ff @(posedge clk_i) begin
        if (first_pair) ends_batch[entered] <= final_packet && left == 32'd1;
        if (result_i) begin
            record <= {cycle, starved, number, logits_i};
            record_last <= ends_batch[left_core];
        end else if (words != 0) record <= record >> 32;
        if (!rst_ni) begin
            {entered, left_core, computing, outstanding, cycle, starved, number, words, sent_words} <= '0;
        end else begin
            cycle <= cycle + 32'd1;
            if (state == IMAGES && !beat_valid && pixel_place && (pair != 0 || admit)) starved <= starved + 32'd1;
            entered <= entered + RW'(first_pair);
            left_core <= left_core + RW'(result_i);
            number <= number + 32'(result_i);
            computing <= computing + (RW+1)'(first_pair) - (RW+1)'(result_i);
            sent_words <= sent_words + 3'(sent);
            outstanding <= outstanding + (RW+1)'(first_pair) - (RW+1)'(sent && &sent_words);
            words <= result_i ? 4'd8 : words - 4'(words != 0);
        end
    end
    // Never full: at most RESULTS records are on their way. Results are more than eight cycles apart.
    stream_fifo #(.WIDTH(33), .DEPTH(RESULTS * 8)) u_output (
        .clk_i(clk_i), .rst_ni(rst_ni), .valid_i(words != 0), .ready_o(), .data_i({record_last && words == 4'd1, record[31:0]}),
        .valid_o(out_valid_o), .ready_i(out_ready_i), .data_o({out_last_o, out_data_o}));
endmodule
