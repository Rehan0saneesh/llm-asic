// Generic testbench for weights2rtl matvec units. Configure with +define+DUT=<module> +define+IN=.. +define+OUT=.. +define+NV=..
`timescale 1ns/1ps
module tb;
  localparam int IN = `IN, OUT = `OUT, NV = `NV;
  logic clk, rst_n, start;
  logic [IN*8-1:0] x;
  logic done;
  logic [OUT*8-1:0] y;
  logic [IN*8-1:0] vecs [NV];
  int f, cyc;

  `DUT dut (.*);
  initial begin clk = 0; rst_n = 0; start = 0; x = '0; end
  always #5 clk = ~clk;

  initial begin
    $readmemh("x.hex", vecs);
    f = $fopen("y.hex", "w");
    repeat (3) @(negedge clk);
    rst_n = 1;
    for (int i = 0; i < NV; i++) begin
      @(negedge clk); x = vecs[i]; start = 1;
      @(negedge clk); start = 0; cyc = 1;
      while (!done) begin @(negedge clk); cyc++; if (cyc > 1000000) $fatal(1, "timeout"); end
      $fwrite(f, "%h %0d\n", y, cyc);
    end
    $fclose(f);
    $finish;
  end
endmodule
