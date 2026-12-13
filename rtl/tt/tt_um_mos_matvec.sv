// Tiny Tapeout wrapper for a hardwired-weight (model-on-silicon) 16x16 INT4 matvec unit.
//
// Pin protocol (all strobes are level signals, sampled through a 2-flop synchronizer, acted on at the rising edge):
//   ui_in[7:0]   data byte (one INT8 element of x)
//   uio_in[0]    WR    : rising edge -> write ui_in into x[wptr], wptr++ (wraps at 16)
//   uio_in[1]    START : rising edge -> run y = requant(W x)   (W, M, SH hardwired in the core)
//   uio_in[2]    RD    : rising edge -> rptr++ (wraps at 16)
//   uio_in[3]    CLR   : rising edge -> wptr = rptr = 0
//   uo_out[7:0]  y[rptr]   (INT8)
//   uio_out[4]   DONE  : high once a result is ready, low while computing
//   uio_out[5]   BUSY
// A full transaction: CLR, 16x WR, START, wait DONE, 16x (read uo_out, RD).
`default_nettype none
module tt_um_mos_matvec (
  input  wire [7:0] ui_in,
  output wire [7:0] uo_out,
  input  wire [7:0] uio_in,
  output wire [7:0] uio_out,
  output wire [7:0] uio_oe,
  input  wire       ena,
  input  wire       clk,
  input  wire       rst_n
);
  localparam int N = 16;

  // ---- strobe synchronizers + rising-edge detect
  logic [3:0] s1, s2, s3;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin s1 <= '0; s2 <= '0; s3 <= '0; end
    else begin s1 <= uio_in[3:0]; s2 <= s1; s3 <= s2; end
  wire [3:0] rise = s2 & ~s3;
  wire wr = rise[0], go = rise[1], rd = rise[2], clr = rise[3];

  // ---- x buffer and pointers
  logic [N*8-1:0] xbuf;
  logic [3:0] wptr, rptr;
  logic core_start, done_flag, busy;
  logic core_done;
  logic [N*8-1:0] y;

  // data byte is sampled with the same 2-cycle latency as the strobe
  logic [7:0] d1, d2;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin d1 <= '0; d2 <= '0; end
    else begin d1 <= ui_in; d2 <= d1; end

  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      xbuf <= '0; wptr <= '0; rptr <= '0; core_start <= 1'b0; done_flag <= 1'b0; busy <= 1'b0;
    end else begin
      core_start <= 1'b0;
      if (clr) begin wptr <= '0; rptr <= '0; end
      if (wr && !busy) begin xbuf[wptr*8 +: 8] <= d2; wptr <= wptr + 1'b1; end
      if (rd) rptr <= rptr + 1'b1;
      if (go && !busy) begin core_start <= 1'b1; busy <= 1'b1; done_flag <= 1'b0; end
      if (core_done) begin busy <= 1'b0; done_flag <= 1'b1; end
    end

  mos_core core (.clk(clk), .rst_n(rst_n), .start(core_start), .x(xbuf), .done(core_done), .y(y));

  assign uo_out  = y[rptr*8 +: 8];
  assign uio_out = {2'b00, busy, done_flag, 4'b0000};
  assign uio_oe  = 8'b0011_0000;

  wire _unused = &{ena, uio_in[7:4], 1'b0};
endmodule
`default_nettype wire
