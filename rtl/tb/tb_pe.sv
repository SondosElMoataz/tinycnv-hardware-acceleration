module tb_pe;
    logic clk = 0;
    logic rst_n, clear, enable, load;
    logic [7:0] pixel;
    logic signed [3:0] weight;
    logic addr;
    logic signed [31:0] sum;

    pe #(.RF_DEPTH(2)) dut (
        .clk_i(clk), .rst_ni(rst_n), .clear_i(clear), .enable_i(enable),
        .activation_i(pixel), .weight_i(weight), .weight_write_i(load),
        .write_addr_i(addr), .read_addr_i(addr), .psum_o(sum)
    );

    task automatic tick(input int expected);
        #5 clk = 1;
        #1;
        if (sum !== expected) $fatal(1, "Expected %0d, got %0d", expected, sum);
        #4 clk = 0;
    endtask

    initial begin
        rst_n = 0;
        clear = 0;
        enable = 0;
        load = 0;
        tick(0);
        rst_n = 1;
        load = 1;
        addr = 0;
        weight = -7;
        tick(0);
        addr = 1;
        weight = 3;
        tick(0);

        load = 0;
        enable = 1;
        addr = 0;
        pixel = 255;
        tick(-1785);
        addr = 1;
        pixel = 15;
        tick(-1740);
        enable = 0;
        tick(-1740);
        enable = 1;
        clear = 1;
        tick(0);
        clear = 0;
        tick(45);
        $finish;
    end
endmodule
