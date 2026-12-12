module tb_dual_port_ram;
    logic clk = 0;
    logic write_en, read_en;
    logic [1:0] wr_addr, rd_addr;
    logic [7:0] wr_data, rd_data;

    dual_port_ram #(.DATA_WIDTH(8), .DEPTH(3)) dut (
        .clk_i(clk), .write_enable_i(write_en), .write_addr_i(wr_addr),
        .write_data_i(wr_data), .read_enable_i(read_en),
        .read_addr_i(rd_addr), .read_data_o(rd_data)
    );

    task automatic tick;
        #5 clk = 1;
        #5 clk = 0;
    endtask

    initial begin
        write_en = 1;
        read_en = 0;
        wr_addr = 2;
        wr_data = 42;
        tick();
        read_en = 1;
        rd_addr = 2;
        wr_data = 99;
        tick();
        if (rd_data !== 42) $fatal(1, "Expected old word on collision");
        read_en = 0;
        write_en = 0;
        tick();
        if (rd_data !== 42) $fatal(1, "Disabled read must hold");
        read_en = 1;
        tick();
        if (rd_data !== 99) $fatal(1, "Expected updated word");
        $finish;
    end
endmodule
