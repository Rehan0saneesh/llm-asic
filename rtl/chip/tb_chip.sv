// Simulation testbench (Verilator): feeds tokens, records the chip's next-token outputs and (optionally) the VMEM after every
// instruction of the first TRACE_TOKENS tokens, for comparison against the golden model (sim_chip.py).
module tb_chip;
`include "mos_chip_cfg.svh"
    logic clk = 0, rst_n = 0, start = 0, seq_reset = 0;
    logic [31:0] tok_in = 0;
    logic [7:0] temp = 0;
    logic busy, done, dbg_ins_done;
    logic [31:0] tok_out;
    logic [15:0] pos, dbg_pc;
`ifndef TB_PIPE
`define TB_PIPE 0
`endif
`ifdef TB_VM_SRAM
    mos_chip #(.VM_SRAM(`TB_VM_SRAM), .PIPE(`TB_PIPE)) dut (.*);
    // VMEM word a, read from the SRAM macro models (byte layout as in sky130/mos_vmem_sram.sv)
    function automatic logic signed [15:0] vmw(longint a);
        longint b = (a < R8) ? 2 * a : a + R8;
        logic [31:0] r = mos_sram_sim::mem[(b >> 2) >> 9][(b >> 2) & 511];
        if (a < R8) return (b & 2) ? r[31:16] : r[15:0];
        return 16'($signed(r[8 * (b & 3) +: 8]));
    endfunction
`else
    mos_chip #(.PIPE(`TB_PIPE)) dut (.*);
    function automatic logic signed [15:0] vmw(longint a);
        return (a < R8) ? $signed(dut.g_vm.vm16[a]) : 16'($signed(dut.g_vm.vm8[a - R8]));
    endfunction
`endif
    always #5 clk = ~clk;

    logic [31:0] toks [0:4095];
    integer ntok, trace_tokens, fo, ft, cyc;
    longint tcyc;
    longint unsigned csum;
    initial begin
        if (!$value$plusargs("NTOK=%d", ntok)) ntok = 16;
        if (!$value$plusargs("TRACE=%d", trace_tokens)) trace_tokens = 0;
        if (!$value$plusargs("TEMP=%d", temp)) temp = 0;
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
                        $fwrite(ft, "%0d\n", vmw(a));
                end
                if (done) break;
            end
            tcyc += cyc;
            csum = 0;
            for (longint a = 0; a < VM_WORDS; a++)
                csum += 64'($unsigned(vmw(a))) * 64'(a + 1);
            $fwrite(fo, "%0d %0d %0d\n", tok_out, cyc, csum);
`ifndef TB_VM_SRAM
            if (n == 0 && $test$plusargs("DUMP")) begin
                $writememh("vm16_t0.hex", dut.g_vm.vm16);
                $writememh("vm8_t0.hex", dut.g_vm.vm8);
            end
`endif
            $fflush(fo);
        end
        $fclose(fo); $fclose(ft);
        $display("DONE %0d tokens, %0d cycles", ntok, tcyc);
        $finish;
    end
endmodule
