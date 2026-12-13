// CONV unit: Mamba-2 causal depthwise conv1d, kernel 4, one channel per 6 cycles (isa.py: Chip._conv).
// History rows H0 (oldest), H1, H2 live in 8-bit VMEM at f3, f3+n, f3+2n; they shift as the new input arrives.
// CROM per channel: [taps (4 x int8, tap t in byte t), bias (int32), {SH[5:0], M[15:0]}].
module mos_conv #(parameter int VA = 13, parameter int CAW = 12) (
    input  logic               clk, rst_n,
    input  logic               go,
    output logic               done,
    input  logic [31:0]        f0, f1, f2, f3, f4, f6,
    output logic [CAW-1:0]     crom_addr,
    input  logic signed [31:0] crom_data,
    output logic [VA-1:0]      vm_raddr,
    input  logic signed [15:0] vm_rdata,
    output logic               vm_we,
    output logic [VA-1:0]      vm_waddr,
    output logic signed [15:0] vm_wdata
);
    localparam int S_IDLE = 0, S_C0 = 1, S_C1 = 2, S_C2 = 3, S_C3 = 4, S_C4 = 5, S_C5 = 6;
    logic [2:0] st;
    logic [15:0] c;
    logic signed [15:0] xr, h0r, h1r, h2r;
    logic [31:0] taps;
    logic signed [31:0] bias;
    logic [15:0] mc;
    logic [5:0]  shc;
    wire [VA-1:0] n = VA'(f4);
    wire [VA-1:0] hb = VA'(f3) + VA'(c);

    wire signed [7:0] t0 = taps[7:0], t1 = taps[15:8], t2 = taps[23:16], t3 = taps[31:24];
    wire signed [35:0] acc = 36'(t0 * h0r) + 36'(t1 * h1r) + 36'(t2 * h2r) + 36'(t3 * xr) + 36'(bias);
    wire signed [52:0] am = 53'(acc) * $signed({1'b0, mc});
    logic signed [52:0] am_r;
    logic signed [7:0] y;
    logic signed [15:0] y16;
    mos_rshr #(.W(53)) u_r (.v(am), .s({1'b0, shc}), .y(am_r));
    mos_sat #(.IW(53), .OW(8)) u_s (.v(am_r), .y(y));
    mos_sat #(.IW(53), .OW(16)) u_s16 (.v(am_r), .y(y16));

    always_comb begin
        vm_raddr = '0; vm_we = 1'b0; vm_waddr = '0; vm_wdata = '0; crom_addr = '0;
        case (st)
            S_C0: begin vm_raddr = VA'(f2) + VA'(c); crom_addr = CAW'(f6) + CAW'(3 * c); end
            S_C1: begin vm_raddr = hb;               crom_addr = CAW'(f6) + CAW'(3 * c) + 1'b1; end
            S_C2: begin vm_raddr = hb + n;           crom_addr = CAW'(f6) + CAW'(3 * c) + 2'd2;
                        vm_we = 1'b1; vm_waddr = hb; vm_wdata = vm_rdata; end
            S_C3: begin vm_raddr = hb + 2 * n;
                        vm_we = 1'b1; vm_waddr = hb + n; vm_wdata = vm_rdata; end
            S_C4: begin vm_we = 1'b1; vm_waddr = hb + 2 * n; vm_wdata = xr; end
            S_C5: begin vm_we = 1'b1; vm_waddr = VA'(f1) + VA'(c); vm_wdata = f0[1] ? y16 : 16'(y); end
            default: ;
        endcase
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= S_IDLE; done <= 1'b0; c <= '0; xr <= '0; h0r <= '0; h1r <= '0; h2r <= '0; taps <= '0;
            bias <= '0; mc <= '0; shc <= '0;
        end else begin
            done <= 1'b0;
            case (st)
                S_IDLE: if (go) begin c <= '0; st <= S_C0; end
                S_C0: begin xr <= vm_rdata; taps <= crom_data; st <= S_C1; end
                S_C1: begin h0r <= vm_rdata; bias <= crom_data; st <= S_C2; end
                S_C2: begin h1r <= vm_rdata; mc <= crom_data[15:0]; shc <= crom_data[21:16]; st <= S_C3; end
                S_C3: begin h2r <= vm_rdata; st <= S_C4; end
                S_C4: st <= S_C5;
                S_C5: begin
                    c <= c + 1'b1;
                    if (c == f4[15:0] - 1) begin st <= S_IDLE; done <= 1'b1; end
                    else st <= S_C0;
                end
                default: st <= S_IDLE;
            endcase
        end
    end
endmodule
