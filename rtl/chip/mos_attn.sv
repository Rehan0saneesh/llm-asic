// ATTN unit: GQA attention for one new token over a T-slot sliding-window KV cache in VMEM (isa.py: Chip._attn).
// Per head: load q into registers; pass 1 = max score; pass 2 = p_t = EXP[min(rshr((mx - s_t)*Ms, SHs), 255)],
// S += p_t, acc[d] += p_t * V[t, d]; then o[d] = sat8(rshr(rshr(acc[d] * RCP[m], shn) * Mo, SHo)).
module mos_attn #(
    parameter int VA = 13, parameter int LIDW = 8, parameter int HDMAX = 32, parameter int HDL = 5,
    parameter int TWL = 5, parameter int PW = 16
) (
    input  logic               clk, rst_n,
    input  logic               go,
    output logic               done,
    input  logic [31:0]        f0, f1, f2, f3, f4, f5, f6, f7, f8, f9, f10, f11, f12, f13, f14, f15,
    input  logic [PW-1:0]      pos,
    output logic [LIDW+7:0]    lrom_addr,
    input  logic [15:0]        lrom_data,
    output logic [VA-1:0]      vm_raddr,
    input  logic signed [15:0] vm_rdata,
    output logic               vm_we,
    output logic [VA-1:0]      vm_waddr,
    output logic signed [15:0] vm_wdata
);
    localparam int AW = 33 + TWL + 1;            // p*v accumulator (u16 p x s16 v)
    localparam int SW = 16 + TWL + 1;            // sum of p
    localparam int S_IDLE = 0, S_WK = 1, S_WV = 2, S_Q = 3, S_MX = 4, S_P2 = 5, S_PE = 6, S_PV = 7, S_NR = 8,
                   S_OUT = 9;
    logic [3:0] st;
    logic [15:0] i, h, t, d, hrep;
    logic [VA-1:0] kvo;                          // kv head offset (kvh*hd)
    logic [HDMAX-1:0][15:0]   qreg;
    logic [HDMAX-1:0][AW-1:0] acc;
    logic signed [39:0] s, mx;
    logic [SW-1:0] S;
    logic [15:0] p, r;
    logic [6:0] shn;
    logic first;

    wire [15:0] Hq = f6[15:0], Hk = f7[15:0], hd = f8[15:0], T = f9[15:0];
    wire [15:0] rep = f15[15:0];                             // Hq / Hk
    wire [VA-1:0] rowsz = VA'(Hk) * VA'(hd);                 // Hk*hd
    wire [VA-1:0] vbase = VA'(f5) + VA'(T) * rowsz;
    wire [TWL:0] slot = TWL'(pos & PW'((1 << f14[4:0]) - 1));
    wire [15:0] nv = (32'(pos) + 1 < 32'(T)) ? 16'(pos + 1'b1) : T;
    wire [VA-1:0] kaddr = VA'(f5) + VA'(t) * rowsz + kvo + VA'(d);
    wire [VA-1:0] vaddr = vbase + VA'(t) * rowsz + kvo + VA'(d);

    // score and softmax datapath
    wire signed [39:0] s_n = s + 40'($signed(qreg[d[HDL-1:0]]) * vm_rdata);
    wire signed [57:0] dm = 58'(mx - s) * $signed({1'b0, f10[15:0]});
    logic signed [57:0] dm_r;
    mos_rshr #(.W(58)) u_rd (.v(dm), .s(f11[6:0]), .y(dm_r));
    wire [7:0] eidx = (dm_r > 58'sd255) ? 8'd255 : dm_r[7:0];
    // normalisation of S
    logic [6:0] sbl;
    mos_bitlen #(.W(SW), .OW(7)) u_bl (.v(S), .n(sbl));
    wire [6:0] shn_c = sbl - 7'd8;
    wire [SW-1:0] m_c = S >> shn_c;
    // output datapath
    wire signed [AW+16:0] ar = (AW+17)'($signed(acc[d[HDL-1:0]])) * $signed({1'b0, r});
    logic signed [AW+16:0] ar_r;
    mos_rshr #(.W(AW + 17)) u_ra (.v(ar), .s(shn), .y(ar_r));
    wire signed [56:0] tm = 57'($signed(ar_r[39:0])) * $signed({1'b0, f12[15:0]});
    logic signed [56:0] tm_r;
    mos_rshr #(.W(57)) u_rt (.v(tm), .s(f13[6:0]), .y(tm_r));
    logic signed [7:0] o8;
    logic signed [15:0] o16;
    mos_sat #(.IW(57), .OW(8)) u_so (.v(tm_r), .y(o8));
    mos_sat #(.IW(57), .OW(16)) u_so16 (.v(tm_r), .y(o16));

    always_comb begin
        vm_raddr = '0; vm_we = 1'b0; vm_waddr = '0; vm_wdata = '0; lrom_addr = '0;
        case (st)
            S_WK: begin vm_raddr = VA'(f3) + VA'(i);
                        vm_we = 1'b1; vm_waddr = VA'(f5) + VA'(slot) * rowsz + VA'(i); vm_wdata = vm_rdata; end
            S_WV: begin vm_raddr = VA'(f4) + VA'(i);
                        vm_we = 1'b1; vm_waddr = vbase + VA'(slot) * rowsz + VA'(i); vm_wdata = vm_rdata; end
            S_Q:  vm_raddr = VA'(f2) + VA'(h) * VA'(hd) + VA'(d);
            S_MX, S_P2: vm_raddr = kaddr;
            S_PE: lrom_addr = {LIDW'(1), eidx};
            S_PV: vm_raddr = vaddr;
            S_NR: lrom_addr = {LIDW'(2), m_c[7:0]};
            S_OUT: begin vm_we = 1'b1; vm_waddr = VA'(f1) + VA'(h) * VA'(hd) + VA'(d); vm_wdata = f0[1] ? o16 : 16'(o8); end
            default: ;
        endcase
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= S_IDLE; done <= 1'b0; i <= '0; h <= '0; t <= '0; d <= '0; hrep <= '0; kvo <= '0; s <= '0;
            mx <= '0; S <= '0; p <= '0; r <= '0; shn <= '0; first <= 1'b0;
            qreg <= '0; acc <= '0;
        end else begin
            done <= 1'b0;
            case (st)
                S_IDLE: if (go) begin i <= '0; h <= '0; hrep <= '0; kvo <= '0; st <= S_WK; end
                S_WK: begin
                    i <= i + 1'b1;
                    if (VA'(i) == rowsz - 1) begin i <= '0; st <= S_WV; end
                end
                S_WV: begin
                    i <= i + 1'b1;
                    if (VA'(i) == rowsz - 1) begin d <= '0; st <= S_Q; end
                end
                S_Q: begin
                    qreg[d[HDL-1:0]] <= vm_rdata;
                    d <= d + 1'b1;
                    if (d == hd - 1) begin d <= '0; t <= '0; s <= '0; first <= 1'b1; st <= S_MX; end
                end
                S_MX: begin
                    d <= d + 1'b1; s <= s_n;
                    if (d == hd - 1) begin
                        d <= '0; s <= '0; t <= t + 1'b1; first <= 1'b0;
                        if (first || s_n > mx) mx <= s_n;
                        if (t == nv - 1) begin
                            t <= '0; S <= '0;
                            acc <= '0;
                            st <= S_P2;
                        end
                    end
                end
                S_P2: begin
                    d <= d + 1'b1; s <= s_n;
                    if (d == hd - 1) begin d <= '0; st <= S_PE; end
                end
                S_PE: begin p <= lrom_data; S <= S + SW'(lrom_data); st <= S_PV; end
                S_PV: begin
                    acc[d[HDL-1:0]] <= $signed(acc[d[HDL-1:0]]) + AW'($signed({1'b0, p}) * vm_rdata);
                    d <= d + 1'b1;
                    if (d == hd - 1) begin
                        d <= '0; s <= '0; t <= t + 1'b1;
                        st <= (t == nv - 1) ? S_NR : S_P2;
                    end
                end
                S_NR: begin r <= lrom_data; shn <= shn_c; d <= '0; st <= S_OUT; end
                S_OUT: begin
                    d <= d + 1'b1;
                    if (d == hd - 1) begin
                        d <= '0;
                        if (h == Hq - 1) begin st <= S_IDLE; done <= 1'b1; end
                        else begin
                            h <= h + 1'b1;
                            if (hrep == rep - 1) begin hrep <= '0; kvo <= kvo + VA'(hd); end
                            else hrep <= hrep + 1'b1;
                            st <= S_Q;
                        end
                    end
                end
                default: st <= S_IDLE;
            endcase
        end
    end
endmodule
