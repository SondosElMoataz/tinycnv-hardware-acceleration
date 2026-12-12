module tb_pe;
    localparam int DEPTH = 16;
    logic clk = 0;
    logic rst_n, clear, enable, load;
    logic [7:0] pixel;
    logic signed [3:0] weight;
    logic [3:0] addr;
    logic signed [31:0] sum;
    logic [7:0] inputs [0:DEPTH-1];
    integer fd, length, expected, x, w, total, count, held;

    pe #(.RF_DEPTH(DEPTH)) dut (
        .clk_i(clk), .rst_ni(rst_n), .clear_i(clear), .enable_i(enable),
        .activation_i(pixel), .weight_i(weight), .weight_write_i(load),
        .write_addr_i(addr), .read_addr_i(addr), .slot_i(1'b0), .psum_o(sum)
    );

    task automatic tick;
        #5 clk = 1;
        #5 clk = 0;
    endtask

    initial begin
        fd = $fopen("build/pe_vectors.txt", "r");
        if (fd == 0) $fatal(1, "Run folded_vectors with --data-root first");
        rst_n = 0;
        clear = 0;
        enable = 0;
        load = 0;
        tick();
        if (sum !== 0) $fatal(1, "Reset failed");
        rst_n = 1;
        total = 0;
        for (int ch = 0; ch < 176; ch++) begin
            if ($fscanf(fd, "%d %d", length, expected) != 2 || length <= 0)
                $fatal(1, "Invalid dot product at channel %0d", ch);
            clear = 1;
            tick();
            if (sum !== 0) $fatal(1, "Clear failed");
            clear = 0;
            for (int base = 0; base < length; base += DEPTH) begin
                count = length - base < DEPTH ? length - base : DEPTH;
                held = sum;
                enable = 0;
                load = 1;
                for (int i = 0; i < count; i++) begin
                    if ($fscanf(fd, "%d %d", x, w) != 2)
                        $fatal(1, "Missing operands");
                    if (x < 0 || x > 255 || w < -7 || w > 7)
                        $fatal(1, "Operand out of range");
                    inputs[i] = x[7:0];
                    weight = w[3:0];
                    addr = i[3:0];
                    tick();
                    if (sum !== held) $fatal(1, "Sum changed during weight load");
                end
                load = 0;
                enable = 1;
                for (int i = 0; i < count; i++) begin
                    addr = i[3:0];
                    pixel = inputs[i];
                    tick();
                end
            end
            if (sum !== expected)
                $fatal(1, "Channel %0d expected %0d got %0d", ch, expected, sum);
            total += length;
        end
        $fclose(fd);
        $display("PASS: 176 dot products, %0d MACs", total);
        $finish;
    end
endmodule
