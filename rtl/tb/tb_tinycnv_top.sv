module tb_tinycnv_top;
    parameter bit ZERO_GATING = 0;
    logic clk = 0, rst_n = 0, start = 0, load = 0;
    logic [1:0] kind;
    logic [13:0] addr;
    logic [31:0] data;
    wire busy, done, valid, write_valid;
    wire [2:0] layer;
    wire [13:0] index;
    wire [11:0] write_index;
    wire signed [31:0] sum;
    wire [3:0] code, write_code;

    // NETLIST: post-route funcsim netlist for SAIF capture. It has no
    // parameters and no RTL hierarchy, so activity counters are skipped.
`ifdef NETLIST
    tinycnv_top dut (
`else
    tinycnv_top #(.ZERO_GATING(ZERO_GATING)) dut (
`endif
        .clk_i(clk), .rst_ni(rst_n), .start_i(start),
        .load_i(load), .kind_i(kind), .addr_i(addr), .data_i(data),
        .busy_o(busy), .done_o(done), .layer_o(layer), .valid_o(valid),
        .index_o(index), .sum_o(sum), .code_o(code),
        .write_o(write_valid), .write_index_o(write_index), .write_code_o(write_code)
    );

    // Count enabled MAC writes separately from issued operations. No activity
    // counters are synthesized into the accelerator.
    wire [63:0] issued, updated;
`ifdef NETLIST
    assign issued = '0;
    assign updated = '0;
`else
    for (genvar r=0; r<8; r++) begin : check_rows
        for (genvar c=0; c<8; c++) begin : check_cols
            assign issued[8*r+c] = dut.array_core.gen_row[r].gen_col[c].u_pe.u_mac.enable_i;
            assign updated[8*r+c] = dut.array_core.gen_row[r].gen_col[c].u_pe.u_mac.update;
        end
    end
`endif
    integer operations, updates;
    always #5 clk <= ~clk;

    logic [31:0] weights [0:11253];
    logic [31:0] thresholds [0:2815];
    logic [7:0] pixels [0:3071];
    logic [35:0] expected [0:28745];
    logic [3:0] outputs [0:7231];
    bit [28745:0] seen;
    bit [7231:0] written;
    integer offset [0:4];
    integer out_base [0:3];
    integer sizes [0:4];
    integer cycles, n, idx, cases;
    string prefix, dir;

    task automatic send(input logic [1:0] target, input int i, input logic [31:0] value);
        load = 1;
        kind = target;
        if (i >= 16384) $fatal(1, "Bad load address");
        addr = i[13:0];
        data = value;
        @(negedge clk);
    endtask

    initial begin
        offset[0]=0; offset[1]=16384; offset[2]=24576; offset[3]=28672; offset[4]=28736;
        sizes[0]=16384; sizes[1]=8192; sizes[2]=4096; sizes[3]=64; sizes[4]=10;
        out_base[0]=0; out_base[1]=4096; out_base[2]=6144; out_base[3]=7168;
        if (!$value$plusargs("IMAGES=%d", cases)) cases = 1;
        if (cases < 1 || cases > 16) $fatal(1, "Invalid image count");
        // Vector folder: checkpoint fixtures by default, or exported goldens.
        if (!$value$plusargs("DIR=%s", dir)) dir = "build/rtl";
        $readmemh({dir,"/weights.hex"}, weights);
        $readmemh({dir,"/thresholds.hex"}, thresholds);
        repeat (2) @(negedge clk);
`ifdef NETLIST
        // glbl.v holds global set/reset for the first 100 ns.
        repeat (10) @(negedge clk);
`endif
        rst_n = 1;
        for (int i=0; i<11254; i++) send(1, i, weights[i]);
        for (int i=0; i<2816; i++) send(2, i, thresholds[i]);
        for (n=0; n<cases; n++) begin
            prefix = $sformatf("%s/%0d_", dir, n);
            $readmemh({prefix,"pixels.hex"}, pixels);
            $readmemh({prefix,"expected.hex"}, expected);
            $readmemh({prefix,"outputs.hex"}, outputs);
            for (int i=0; i<3072; i++) send(0, i, {24'b0,pixels[i]});
            load = 0;
            start = 1;
            @(negedge clk);
            start = 0;
            cycles = 0;
            operations = 0;
            updates = 0;
            for (int i=0; i<28746; i++) seen[i] = 0;
            written = '0;
            while (!done) begin
                if (!busy || cycles > 150000) $fatal(1,"Controller stalled");
                if (valid) begin
                    idx = offset[layer] + int'(index);
                    if (idx >= 28746 || int'(index) >= sizes[layer] || seen[idx] ||
                        sum !== expected[idx][35:4] || code !== expected[idx][3:0])
                        $fatal(1,"Image %0d layer %0d index %0d got %0d/%0d expected %0d/%0d",
                               n,layer,index,sum,code,$signed(expected[idx][35:4]),expected[idx][3:0]);
                    seen[idx] = 1;
                end
                if (write_valid) begin
                    if (layer >= 4 || !valid || int'(write_index) >= (layer == 3 ? 64 : sizes[layer]/4)) $fatal(1,"Unexpected write");
                    idx = out_base[layer[1:0]] + int'(write_index);
                    if (written[idx] || write_code !== outputs[idx])
                        $fatal(1,"Output mismatch image %0d layer %0d index %0d",n,layer,write_index);
                    written[idx] = 1;
                end
                operations += $countones(issued);
                updates += $countones(updated);
                cycles++;
                @(negedge clk);
            end
            if (!( &seen) || !( &written)) $fatal(1,"Missing outputs");
`ifndef NETLIST
            if (operations != 2867840 || (ZERO_GATING ? updates >= operations : updates != operations))
                $fatal(1, "Invalid operation counts %0d/%0d",updates,operations);
`endif
            $display("PASS image=%0d gating=%0b cycles=%0d issued=%0d updates=%0d",
                     n,ZERO_GATING,cycles,operations,updates);
            @(negedge clk);
        end
        $finish;
    end
endmodule
