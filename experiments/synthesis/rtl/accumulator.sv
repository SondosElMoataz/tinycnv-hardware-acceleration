// Partial sums in LUTRAM: one read-modify-write port and one read port. scale_i weighs the held sum by 16, which joins the
// high-nibble pass of an 8-bit input with the low-nibble pass that follows it.
// use_dsp: without it Vivado 2026.2 moves adders behind the DSP cascade into further, unregistered DSPs.
(* use_dsp = "no" *)
module accumulator #(
    parameter int SLOTS = 8,
    localparam int SLOT_WIDTH = $clog2(SLOTS)
) (
    input  logic                  clk_i,
    input  logic                  valid_i,
    input  logic                  first_i,
    input  logic                  scale_i,
    input  logic [SLOT_WIDTH-1:0] slot_i,
    input  logic signed [17:0]    step_i,
    input  logic [SLOT_WIDTH-1:0] read_slot_i,
    output logic [17:0]           sum_o
);
    (* ram_style = "distributed" *) logic signed [17:0] sums [0:SLOTS-1];
    wire signed [17:0] old = sums[slot_i];
    wire signed [17:0] held = first_i ? 18'sd0 : scale_i ? old <<< 4 : old;
    (* use_dsp = "no" *) wire signed [17:0] next = held + step_i;
    always_ff @(posedge clk_i) if (valid_i) sums[slot_i] <= next;
    assign sum_o = sums[read_slot_i];
endmodule
