# Does the block design accept an AXI stream wider than 512 bytes? FINN wires weights through such streams.
# 512 bytes is the control: if it fails, the test itself is broken. Takes about a minute; synthesizes a toy.
set out [file join $::env(FINN_BUILD_DIR) wide_stream]
file delete -force $out
file mkdir $out

proc try_width {out bytes} {
    set bits [expr {8 * $bytes}]
    set source [file join $out w$bytes.v]
    set handle [open $source w]
    puts $handle "module wide_source_$bytes (
  (* X_INTERFACE_PARAMETER = \"ASSOCIATED_BUSIF m_axis_0, ASSOCIATED_RESET ap_rst_n\" *)
  (* X_INTERFACE_INFO = \"xilinx.com:signal:clock:1.0 ap_clk CLK\" *) input ap_clk,
  (* X_INTERFACE_PARAMETER = \"POLARITY ACTIVE_LOW\" *) input ap_rst_n,
  input m_axis_0_tready, output m_axis_0_tvalid, output reg \[$bits-1:0\] m_axis_0_tdata);
  assign m_axis_0_tvalid = 1'b1;
  always @(posedge ap_clk) if (!ap_rst_n) m_axis_0_tdata <= 1; else if (m_axis_0_tready) m_axis_0_tdata <= {m_axis_0_tdata\[$bits-2:0\], m_axis_0_tdata\[$bits-1\]};
endmodule
module wide_sink_$bytes (
  (* X_INTERFACE_PARAMETER = \"ASSOCIATED_BUSIF in1_V, ASSOCIATED_RESET ap_rst_n\" *)
  (* X_INTERFACE_INFO = \"xilinx.com:signal:clock:1.0 ap_clk CLK\" *) input ap_clk,
  (* X_INTERFACE_PARAMETER = \"POLARITY ACTIVE_LOW\" *) input ap_rst_n,
  input \[$bits-1:0\] in1_V_TDATA, input in1_V_TVALID, output in1_V_TREADY, output reg parity);
  assign in1_V_TREADY = 1'b1;
  always @(posedge ap_clk) parity <= in1_V_TVALID & ^in1_V_TDATA;
endmodule"
    close $handle
    create_project -force w$bytes [file join $out w$bytes] -part $::env(FPGA_PART)
    add_files -norecurse $source
    update_compile_order -fileset sources_1
    create_bd_design wide
    create_bd_cell -type hier -reference wide_source_$bytes src
    create_bd_cell -type hier -reference wide_sink_$bytes dst
    connect_bd_intf_net [get_bd_intf_pins src/m_axis_0] [get_bd_intf_pins dst/in1_V]
    foreach pin {ap_clk ap_rst_n} {
        make_bd_pins_external [get_bd_pins src/$pin] -name $pin
        connect_bd_net [get_bd_ports $pin] [get_bd_pins dst/$pin]
    }
    make_bd_pins_external [get_bd_pins dst/parity] -name parity
    validate_bd_design
    save_bd_design
    set design [get_files wide.bd]
    set_property SYNTH_CHECKPOINT_MODE None $design
    generate_target all $design
    add_files -norecurse [make_wrapper -files $design -top]
    update_compile_order -fileset sources_1
    synth_design -top wide_wrapper -mode out_of_context
    # Every bit of the source must survive the connection.
    set registers [llength [all_registers]]
    if {$registers < $bits} { error "only $registers of $bits registers left: the stream was truncated" }
}

foreach bytes {512 576} {
    if {[catch {try_width $out $bytes} message]} {
        set result($bytes) "FAIL: $message"
    } else {
        set result($bytes) PASS
    }
    catch {close_project}
}
puts "WIDE_STREAM 512 bytes: $result(512)"
puts "WIDE_STREAM 576 bytes: $result(576)"
if {$result(512) ne "PASS"} {
    puts "WIDE_STREAM result: the test itself does not work here; send this output"
    exit 1
}
puts "WIDE_STREAM result: build [expr {$result(576) eq {PASS} ? {v2_throughput} : {v2_throughput_narrow}}]"
