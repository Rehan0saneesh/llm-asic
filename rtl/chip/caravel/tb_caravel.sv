// Testbench for mos_caravel_core (VMEM in SRAM, gated unit clock): feeds tokens over Wishbone with random idle gaps
// (so commands land in both clk phases of a unit step), then a few over the GPIO interface, and writes the next
// tokens to caravel_tokens.txt. run_tb_caravel.sh compares them with sim_chip.py's out_tokens.txt.
module tb_caravel;
    logic clk = 0, rst = 1;
    logic stb = 0, cyc = 0, we = 0;
    logic [31:0] adr = 0, dat = 0;
    logic ack;
    logic [31:0] dato;
    logic [37:0] io_in = 0, io_out, io_oeb;
    logic [2:0] irq;
`ifndef TB_PIPE
`define TB_PIPE 0
`endif
`ifdef FUNCTIONAL                                   // gate-level sim (sky130/gls/run_gls.sh): the netlist has no parameters
`define TB_CORE_P
`else
`define TB_CORE_P #(.PIPE(`TB_PIPE))
`endif
    mos_caravel_core `TB_CORE_P dut (.wb_clk_i(clk), .wb_rst_i(rst), .wbs_stb_i(stb), .wbs_cyc_i(cyc), .wbs_we_i(we),
        .wbs_sel_i(4'hf), .wbs_dat_i(dat), .wbs_adr_i(adr), .wbs_ack_o(ack), .wbs_dat_o(dato),
        .io_in, .io_out, .io_oeb, .irq);
    always #5 clk = ~clk;

    task automatic wb(input logic w, input logic [7:0] a, input logic [31:0] d, output logic [31:0] r);
        @(negedge clk); stb = 1; cyc = 1; we = w; adr = 32'h3000_0000 | a; dat = d;
        do @(posedge clk); while (!ack);
        #1 r = dato; @(negedge clk); stb = 0; cyc = 0; we = 0;
    endtask

    logic [31:0] toks [0:4095];
    integer ntok, ngpio, fo, seed = 1, gap, temp;
    logic [31:0] r;
    int ntog;
    initial begin
        if (!$value$plusargs("NTOK=%d", ntok)) ntok = 16;
        if (!$value$plusargs("NGPIO=%d", ngpio)) ngpio = 4;
        if (!$value$plusargs("TEMP=%d", temp)) temp = 0;   // multiple of 4: the GPIO pins carry temp / 4
        $readmemh("tokens.hex", toks);
        fo = $fopen("caravel_tokens.txt", "w");
        repeat (4) @(negedge clk); rst = 0; repeat (4) @(negedge clk);
        wb(1, 8'h04, 1, r);                                  // sequence reset
        do wb(0, 8'h08, 0, r); while (r[0]);
        if (temp != 0) begin
            wb(1, 8'h10, temp, r); wb(0, 8'h10, 0, r);
            if (r != temp) begin $display("ERROR: TEMP readback %0d", r); $finish; end
        end
        if ($test$plusargs("VCD")) begin                    // switching activity of the tokens (power analysis)
            $dumpfile("tokens.vcd");
            $dumpvars(1, dut);                               // the design's own nets (a flat netlist: all of them)
        end
        for (int n = 0; n < ntok - ngpio; n++) begin
            gap = seed + n;
            repeat ($urandom(gap) % 3) @(negedge clk);       // vary the phase
            wb(1, 8'h00, toks[n], r);
            do wb(0, 8'h08, 0, r); while (r[0] || !r[1]);    // wait !busy && done_sticky
            wb(0, 8'h0C, 0, r);
            $fwrite(fo, "%0d\n", r);
        end
        // GPIO mode: token on io[13:8], start = rising edge of io[14]; io[23] toggles once per token
        io_in[29:26] = 4'(temp / 4); io_in[25] = 1; repeat (4) @(negedge clk);
        for (int n = ntok - ngpio; n < ntok; n++) begin
            logic t0;
            t0 = io_out[23];
            io_in[13:8] = toks[n][5:0];
            repeat (n % 3 + 1) @(negedge clk);
            io_in[14] = 1; repeat (4) @(negedge clk); io_in[14] = 0;
            ntog = 0;
            while (io_out[22] || io_out[23] == t0) begin
                logic prev; prev = io_out[23]; @(negedge clk); if (io_out[23] != prev) ntog++;
            end
            repeat (4) @(negedge clk);
            if (io_out[23] == t0) begin $display("ERROR: done toggled an even number of times"); $finish; end
            $fwrite(fo, "%0d\n", io_out[21:16]);
        end
        $fclose(fo);
        $display("DONE %0d tokens", ntok);
        $finish;
    end
endmodule
