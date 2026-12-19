// VMEM in SKY130 OpenRAM macros: sky130_sram_2kbyte_1rw1r_32x512_8 (512 x 32 bit, byte write mask,
// port 0 read/write used for writes, port 1 read-only used for reads). Used by mos_chip when VM_SRAM = 1.
//
// Byte-packed layout: 16-bit word a < R8 at byte 2a, 8-bit word a >= R8 at byte a + R8.
// Row = byte >> 2 (4 bytes per row), macro = row >> 9, row in macro = row[8:0]. A 16-bit word is 2-byte aligned,
// so it never straddles a row. MOS-NanoH: 2*2496 + 4718 = 9,710 bytes -> 2,428 rows -> 5 macros (10,240 bytes).
//
// Timing. One unit step = two clk cycles; ph = 0 in the first (A), 1 in the second (B):
//   read : port 1 latches raddr at the end of A (csb1 = ph), the macro drives dout1 during B, and the units
//          (on gclk) consume rdata at the end of B.
//   write: port 0 latches waddr/wdata/we at the end of B (csb0 = ~(we & ph)), and the macro writes the array at the
//          falling edge in A of the next step, i.e. before that step's read is latched. No forwarding is needed, and
//          the two ports never access the array on the same edge.
// RDREG = 1 (mos_chip VM_SRAM = 2): one unit step = three clk cycles A, B, C. Port 1 latches raddr at the end of A,
//   the macro drives dout1 after the falling edge in B, and rdata is a register loaded at the end of B, so the units
//   get all of C (a full period) to use it. Port 0 latches the write at the end of C; the array is written at the
//   falling edge in the next step's A, again before that step's read.
module mos_vmem_sram #(
    parameter int VA = 13,
    parameter int VM_WORDS = 7214,
    parameter int R8 = 2496,
    parameter bit RDREG = 1'b0
) (
    input  logic                 clk,
    input  logic                 ph,       // last cycle of the unit step (B, or C with RDREG): write latched
    input  logic                 pa,       // first cycle (A): read address latched
    input  logic                 pb,       // cycle B: with RDREG, read data registered at its end
    input  logic [VA-1:0]        raddr,
    output logic signed [15:0]   rdata,
    input  logic                 we,
    input  logic [VA-1:0]        waddr,
    input  logic [15:0]          wdata
);
    localparam int BYTES = 2 * R8 + (VM_WORDS - R8);
    localparam int ROWS  = (BYTES + 3) / 4;
    localparam int NM    = (ROWS + 511) / 512;
    localparam int BW    = VA + 2;                       // byte address width (with headroom)

    function automatic logic [BW-1:0] baddr(input logic [VA-1:0] a);
        baddr = (a < VA'(R8)) ? BW'({a, 1'b0}) : BW'(a) + BW'(R8);
    endfunction

    wire [BW-1:0] rb = baddr(raddr), wb = baddr(waddr);
    wire r16 = raddr < VA'(R8), w16 = waddr < VA'(R8);
    wire [31:0] rrow = 32'(rb >> 2), wrow = 32'(wb >> 2);
    wire [31:0] rmac = rrow >> 9, wmac = wrow >> 9;

    // write lane: 16-bit words at byte lane 0 or 2, 8-bit words at any lane
    wire [1:0] wl = wb[1:0];
    wire [3:0]  wmask = w16 ? (wl[1] ? 4'b1100 : 4'b0011) : (4'b0001 << wl);
    wire [31:0] wdin  = w16 ? {wdata, wdata} : {4{wdata[7:0]}};

    logic [31:0] dout [NM];
    for (genvar m = 0; m < NM; m++) begin : g_m
        sky130_sram_2kbyte_1rw1r_32x512_8
`ifndef SYNTHESIS
            #(.ID(m))
`endif
        u_ram (
            .clk0(clk), .csb0(~(we & ph & (wmac == 32'(m)))), .web0(1'b0), .wmask0(wmask), .addr0(wrow[8:0]),
            .din0(wdin), .dout0(),
            .clk1(clk), .csb1(~pa | (rmac != 32'(m))), .addr1(rrow[8:0]), .dout1(dout[m]));
    end

    wire [31:0] rw = dout[rmac];
    wire [1:0]  rl = rb[1:0];
    wire [7:0]  rbyte = rw[8 * rl +: 8];
    logic signed [15:0] rd;
    always_comb begin
        if (r16) rd = rl[1] ? rw[31:16] : rw[15:0];
        else     rd = {{8{rbyte[7]}}, rbyte};
    end
    if (RDREG) begin : g_rq
        logic signed [15:0] rq;
        always_ff @(posedge clk) if (pb) rq <= rd;
        assign rdata = rq;
    end else begin : g_rc
        assign rdata = rd;
    end
endmodule
