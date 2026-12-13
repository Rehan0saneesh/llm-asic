// Simulation testbench (Verilator): feeds tokens, records the chip's next-token outputs and (optionally) the VMEM after every
// instruction of the first TRACE_TOKENS tokens, for comparison against the golden model (sim_chip.py).
module tb_chip;
`include "mos_chip_cfg.svh"
    logic clk = 0, rst_n = 0, start = 0, seq_reset = 0;
    logic [31:0] tok_in = 0;
    logic busy, done, dbg_ins_done;
    logic [31:0] tok_out;
    logic [15:0] pos, dbg_pc;
    mos_chip dut (.*);
    always #5 clk = ~clk;

    logic [31:0] toks [0:4095];
    integer ntok, trace_tokens, fo, ft, cyc;
    longint tcyc;
    longint unsigned csum;
    initial begin
        if (!$value$plusargs("NTOK=%d", ntok)) ntok = 16;
        if (!$value$plusargs("TRACE=%d", trace_tokens)) trace_tokens = 0;
        $readmemh("tokens.hex", toks);
        fo = $fopen("out_tokens.txt", "w");
        ft = $fopen("trace.txt", "w");
        repeat (3) @(negedge clk);
        rst_n = 1;
        @(negedge clk); seq_reset = 1; @(negedge clk); seq_reset = 0;
        while (busy) @(negedge clk);
        tcyc = 0;
        for (int n = 0; n < ntok; n++) begin
            tok_in = toks[n]; start = 1; @(negedge clk); start = 0;
            cyc = 0;
            forever begin
                @(negedge clk); cyc++;
                if (n < trace_tokens && dbg_ins_done) begin
                    $fwrite(ft, "T %0d PC %0d\n", n, dbg_pc);
                    for (int a = 0; a < VM_WORDS; a++)
                        $fwrite(ft, "%0d\n", (a < R8) ? $signed(dut.vm16[a]) : $signed(dut.vm8[a - R8]));
                end
                if (done) break;
            end
            tcyc += cyc;
            csum = 0;
            for (longint a = 0; a < VM_WORDS; a++)
                csum += 64'((a < R8) ? dut.vm16[a] : {{8{dut.vm8[a - R8][7]}}, dut.vm8[a - R8]}) * 64'(a + 1);
            $fwrite(fo, "%0d %0d %0d\n", tok_out, cyc, csum);
            if (n == 0 && $test$plusargs("DUMP")) begin
                $writememh("vm16_t0.hex", dut.vm16);
                $writememh("vm8_t0.hex", dut.vm8);
            end
            $fflush(fo);
        end
        $fclose(fo); $fclose(ft);
        $display("DONE %0d tokens, %0d cycles", ntok, tcyc);
        $finish;
    end
endmodule
