// Pin-level testbench: drives the Tiny Tapeout protocol exactly like the RP2040 on a TT demo board would.
`timescale 1ns/1ps
module tb_tt;
  localparam int N = 16, NV = `NV;
  logic clk, rst_n, ena;
  logic [7:0] ui_in, uio_in;
  wire  [7:0] uo_out, uio_out, uio_oe;
  logic [N*8-1:0] vecs [NV];
  int f, waitc;

  tt_um_mos_matvec dut (.*);
  initial begin clk = 0; rst_n = 0; ena = 1; ui_in = 0; uio_in = 0; end
  always #20 clk = ~clk;            // 25 MHz

  task automatic pulse(input int bit_i);
    uio_in[bit_i] = 1'b1; repeat (3) @(negedge clk);
    uio_in[bit_i] = 1'b0; repeat (3) @(negedge clk);
  endtask

  initial begin
    $readmemh("x.hex", vecs);
    f = $fopen("y.hex", "w");
    repeat (4) @(negedge clk);
    rst_n = 1;
    repeat (2) @(negedge clk);
    for (int v = 0; v < NV; v++) begin
      pulse(3);                                       // CLR
      for (int i = 0; i < N; i++) begin ui_in = vecs[v][i*8 +: 8]; pulse(0); end
      pulse(1);                                       // START
      waitc = 0;
      while (!uio_out[4]) begin @(negedge clk); waitc++; if (waitc > 10000) $fatal(1, "no DONE"); end
      begin
        logic [N*8-1:0] y;
        y = '0;
        for (int i = 0; i < N; i++) begin y[i*8 +: 8] = uo_out; pulse(2); end
        $fwrite(f, "%h %0d\n", y, waitc);
      end
    end
    $fclose(f);
    $finish;
  end
endmodule
