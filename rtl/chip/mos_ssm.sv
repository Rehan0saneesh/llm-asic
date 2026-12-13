// SSM unit: Mamba-2 selective-state update for one token (isa.py: Chip._ssm).
// Per head h: dt and exp(dt*A) come from per-head tables indexed by the dt projection (int8 index, or int16 with
// 257-knot linear interpolation when f0[7] = F_INTERP). Per (p, n):
//   s' = sat16(rshr(s*dA + rshr(rshr(dt*x*B, S1)*Mb, SHb), 16))
//   y[p] = sat16(rshr(rshr((sum_n s'*C) <<SD + Dq*x, S2) * My, SHy))
// CROM at f13: [S1, S2], then per head [Mb, SHb, My, SHy, SD, Dq] (per-head state / per-group output scales).
module mos_ssm #(parameter int VA = 13, parameter int LIDW = 8, parameter int CAW = 12) (
    input  logic               clk, rst_n,
    input  logic               go,
    output logic               done,
    input  logic [31:0]        f0, f1, f2, f3, f4, f5, f6, f7, f8, f9, f10, f11, f12, f13, f14, f15,
    output logic [LIDW+7:0]    lrom_addr,
    input  logic [15:0]        lrom_data,
    output logic [CAW-1:0]     crom_addr,
    input  logic signed [31:0] crom_data,
    output logic [VA-1:0]      vm_raddr,
    input  logic signed [15:0] vm_rdata,
    output logic               vm_we,
    output logic [VA-1:0]      vm_waddr,
    output logic signed [15:0] vm_wdata
);
    localparam int S_IDLE = 0, S_PRM = 1, S_H0 = 2, S_T0 = 3, S_T1 = 4, S_T2 = 5, S_T3 = 6, S_H1 = 7, S_P0 = 8,
                   S_N0 = 9, S_N1 = 10, S_N2 = 11, S_PE = 12, S_PG = 13;
    logic [3:0] st;
    logic [2:0] k;
    logic [15:0] h, p, nn, hg, gb;
    logic [VA-1:0] xi, sti;                 // running indices: h*P+p, (h*P+p)*N+n
    logic signed [15:0] dtr;                // dt projection value (index / interpolation input)
    logic [15:0] dtv, dA, l0;
    logic signed [31:0] Dq, sd;
    logic [15:0] Mb, My;
    logic [6:0] SHb, SHy, S1, S2;
    logic signed [15:0] xr, br, cr;
    logic signed [39:0] accy;

    wire ip = f0[7];
    wire [15:0] H = f7[15:0], P = f8[15:0], N = f9[15:0], hpg = f10[15:0];

    // table addressing: int8 mode {lut+h, dt[7:0]} ; interp mode (lut + 2h)*256 + (dt>>8)+128 (+1)
    wire [8:0] ii = 9'($signed(dtr[15:8]) + 9'sd128);
    wire [LIDW+7:0] tb_dt = ip ? (LIDW+8)'(((LIDW+8)'(f11) + (LIDW+8)'(2 * h)) << 8) + (LIDW+8)'(ii)
                               : {LIDW'(f11) + LIDW'(h), dtr[7:0]};
    wire [LIDW+7:0] tb_dA = ip ? (LIDW+8)'(((LIDW+8)'(f12) + (LIDW+8)'(2 * h)) << 8) + (LIDW+8)'(ii)
                               : {LIDW'(f12) + LIDW'(h), dtr[7:0]};
    // interpolation: l0 + rshr((l1 - l0) * frac, 8), unsigned tables
    wire signed [25:0] dl = 26'(($signed({1'b0, lrom_data}) - $signed({1'b0, l0})) * $signed({1'b0, dtr[7:0]}));
    logic signed [25:0] dl_r;
    mos_rshr #(.W(26)) u_ri (.v(dl), .s(7'd8), .y(dl_r));
    wire [15:0] lint = 16'($signed({1'b0, l0}) + dl_r);

    // state update datapath
    wire signed [32:0] dx   = 33'($signed({1'b0, dtv}) * xr);
    wire signed [48:0] dxb  = 49'(dx * br);
    logic signed [48:0] dxb_r;
    mos_rshr #(.W(49)) u_r1 (.v(dxb), .s(S1), .y(dxb_r));
    wire signed [65:0] dxbm = 66'(dxb_r) * $signed({1'b0, Mb});
    logic signed [65:0] term;
    mos_rshr #(.W(66)) u_rb (.v(dxbm), .s(SHb), .y(term));
    wire signed [66:0] snew = 67'($signed(vm_rdata) * $signed({1'b0, dA})) + 67'(term);
    logic signed [66:0] snew_r;
    mos_rshr #(.W(67)) u_rs (.v(snew), .s(7'd16), .y(snew_r));
    logic signed [15:0] s2;
    mos_sat #(.IW(67), .OW(16)) u_ss (.v(snew_r), .y(s2));
    wire signed [39:0] accy_n = accy + 40'(s2 * cr);

    // output datapath
    logic signed [39:0] accy_dn;
    mos_rshr #(.W(40)) u_rd (.v(accy), .s(7'(-sd)), .y(accy_dn));
    wire signed [56:0] yacc = (sd >= 0 ? (57'(accy) <<< sd[4:0]) : 57'(accy_dn)) + 57'(Dq * xr);
    logic signed [56:0] yacc_r;
    mos_rshr #(.W(57)) u_r2 (.v(yacc), .s(S2), .y(yacc_r));
    wire signed [73:0] ym = 74'(yacc_r) * $signed({1'b0, My});
    logic signed [73:0] ym_r;
    mos_rshr #(.W(74)) u_ry (.v(ym), .s(SHy), .y(ym_r));
    logic signed [15:0] y16;
    mos_sat #(.IW(74), .OW(16)) u_sy (.v(ym_r), .y(y16));
    // second output (f0[8] = F_AUX): per-channel {SH, M} from CROM at f15
    wire signed [73:0] gm = 74'(yacc_r) * $signed({1'b0, crom_data[15:0]});
    logic signed [73:0] gm_r;
    mos_rshr #(.W(74)) u_rg (.v(gm), .s({1'b0, crom_data[21:16]}), .y(gm_r));
    logic signed [15:0] yg16;
    mos_sat #(.IW(74), .OW(16)) u_sg (.v(gm_r), .y(yg16));

    always_comb begin
        vm_raddr = '0; vm_we = 1'b0; vm_waddr = '0; vm_wdata = '0; crom_addr = '0; lrom_addr = '0;
        case (st)
            S_PRM: crom_addr = CAW'(f13) + CAW'(k);
            S_H0:  vm_raddr = VA'(f5) + VA'(h);
            S_T0:  lrom_addr = tb_dt;                       // dt table (knot i)
            S_T1:  lrom_addr = tb_dt + 1'b1;                // dt table (knot i+1, interp only)
            S_T2:  lrom_addr = tb_dA;
            S_T3:  lrom_addr = tb_dA + 1'b1;
            S_H1:  crom_addr = CAW'(f13) + CAW'(2) + CAW'(6 * h) + CAW'(k);
            S_P0:  vm_raddr = VA'(f2) + xi;
            S_N0:  vm_raddr = VA'(f3) + VA'(gb) + VA'(nn);
            S_N1:  vm_raddr = VA'(f4) + VA'(gb) + VA'(nn);
            S_N2: begin
                vm_raddr = VA'(f6) + sti;
                vm_we = 1'b1; vm_waddr = VA'(f6) + sti; vm_wdata = s2;
            end
            S_PE: begin vm_we = 1'b1; vm_waddr = VA'(f1) + xi; vm_wdata = y16; end
            S_PG: begin
                crom_addr = CAW'(f15) + CAW'(xi);
                vm_we = 1'b1; vm_waddr = VA'(f14) + xi; vm_wdata = yg16;
            end
            default: ;
        endcase
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= S_IDLE; done <= 1'b0; k <= '0; h <= '0; p <= '0; nn <= '0; hg <= '0; gb <= '0; xi <= '0;
            sti <= '0; dtr <= '0; dtv <= '0; dA <= '0; l0 <= '0; Dq <= '0; sd <= '0; Mb <= '0; My <= '0;
            SHb <= '0; SHy <= '0; S1 <= '0; S2 <= '0; xr <= '0; br <= '0; cr <= '0; accy <= '0;
        end else begin
            done <= 1'b0;
            case (st)
                S_IDLE: if (go) begin
                    k <= '0; h <= '0; hg <= '0; gb <= '0; xi <= '0; sti <= '0; st <= S_PRM;
                end
                S_PRM: begin
                    if (k == 3'd0) S1 <= crom_data[6:0];
                    else S2 <= crom_data[6:0];
                    k <= k + 1'b1;
                    if (k == 3'd1) st <= S_H0;
                end
                S_H0: begin dtr <= ip ? vm_rdata : 16'($signed(vm_rdata[7:0])); st <= S_T0; end
                S_T0: begin l0 <= lrom_data; dtv <= lrom_data; st <= ip ? S_T1 : S_T2; end
                S_T1: begin dtv <= lint; st <= S_T2; end
                S_T2: begin l0 <= lrom_data; dA <= lrom_data; k <= '0; st <= ip ? S_T3 : S_H1; end
                S_T3: begin dA <= lint; k <= '0; st <= S_H1; end
                S_H1: begin                                  // per-head constants, 6 CROM words
                    case (k)
                        3'd0: Mb  <= crom_data[15:0];
                        3'd1: SHb <= crom_data[6:0];
                        3'd2: My  <= crom_data[15:0];
                        3'd3: SHy <= crom_data[6:0];
                        3'd4: sd  <= crom_data;
                        default: Dq <= crom_data;
                    endcase
                    k <= k + 1'b1;
                    if (k == 3'd5) begin p <= '0; st <= S_P0; end
                end
                S_P0: begin xr <= vm_rdata; accy <= '0; nn <= '0; st <= S_N0; end
                S_N0: begin br <= vm_rdata; st <= S_N1; end
                S_N1: begin cr <= vm_rdata; st <= S_N2; end
                S_N2: begin
                    accy <= accy_n;
                    sti <= sti + 1'b1;
                    nn <= nn + 1'b1;
                    st <= (nn == N - 1) ? S_PE : S_N0;
                end
                S_PE: if (f0[8]) st <= S_PG; else begin
                    xi <= xi + 1'b1;
                    p <= p + 1'b1;
                    if (p == P - 1) begin
                        if (h == H - 1) begin st <= S_IDLE; done <= 1'b1; end
                        else begin
                            h <= h + 1'b1;
                            if (hg == hpg - 1) begin hg <= '0; gb <= gb + N; end
                            else hg <= hg + 1'b1;
                            st <= S_H0;
                        end
                    end else st <= S_P0;
                end
                S_PG: begin
                    xi <= xi + 1'b1;
                    p <= p + 1'b1;
                    if (p == P - 1) begin
                        if (h == H - 1) begin st <= S_IDLE; done <= 1'b1; end
                        else begin
                            h <= h + 1'b1;
                            if (hg == hpg - 1) begin hg <= '0; gb <= gb + N; end
                            else hg <= hg + 1'b1;
                            st <= S_H0;
                        end
                    end else st <= S_P0;
                end
                default: st <= S_IDLE;
            endcase
        end
    end
endmodule
