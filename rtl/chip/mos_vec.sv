// NORM / LUT / EWMUL / ARGMAX unit (isa.py: _norm, _lut, _ewmul, _argmax). One VMEM read per cycle.
module mos_vec #(
    parameter int VA = 13, parameter int LIDW = 8, parameter int CAW = 12, parameter int TW = 6
) (
    input  logic               clk, rst_n,
    input  logic               go,
    input  logic [3:0]         op,                 // isa opcode
    output logic               done,
    input  logic [31:0]        f0, f1, f2, f3, f4, f5, f6, f7, f8, f10, f11,
    input  logic [LIDW-1:0]    lid,                // resolved LUT id (indirection applied)
    output logic [LIDW+7:0]    lrom_addr,
    input  logic [15:0]        lrom_data,
    output logic [CAW-1:0]     crom_addr,
    input  logic signed [31:0] crom_data,
    output logic [VA-1:0]      vm_raddr,
    input  logic signed [15:0] vm_rdata,
    output logic               vm_we,
    output logic [VA-1:0]      vm_waddr,
    output logic signed [15:0] vm_wdata,
    output logic [TW-1:0]      tokout
);
    localparam int OP_NORM = 3, OP_LUT = 4, OP_EWMUL = 5, OP_ARGMAX = 10;
    localparam int S_IDLE = 0, S_SS = 1, S_RSQ = 2, S_NOUT = 3, S_LUT = 4, S_EA = 5, S_EB = 6, S_ARG = 7,
                   S_LUT2 = 8, S_EPS = 9;
    logic [15:0] gi;                                   // group index (per-group EPS, f0[9] = F_GEPS)
    localparam int SSW = 48;
    logic [3:0] st;
    logic signed [15:0] l0;
    logic [31:0] i, g0;                                // 32-bit: ARGMAX over a 131072-token vocab
    logic [SSW-1:0] ss;
    logic [5:0] e;
    logic [15:0] r;
    logic signed [15:0] areg, best;

    wire [31:0] n = f4, n2 = f5;
    wire signed [15:0] v = vm_rdata;

    // NORM datapath
    wire [31:0] v2 = 32'($signed(v) * $signed(v));
    logic [6:0] bl;
    mos_bitlen #(.W(SSW), .OW(7)) u_bl (.v(ss), .n(bl));
    wire [6:0] e_c = (bl > 7'd15) ? ((bl - 7'd15) >> 1) : 7'd0;
    wire [SSW-1:0] m_c = ss >> (2 * e_c);
    wire signed [33:0] vr = 34'($signed(v) * $signed({1'b0, r}));
    logic signed [33:0] t_c;
    mos_rshr #(.W(34)) u_rt (.v(vr), .s(7'(e) + 7'd8), .y(t_c));
    // gamma word: {2'b0, SH[5:0], G[23:0] signed}
    wire signed [49:0] tg = 50'($signed(t_c[24:0]) * $signed(crom_data[23:0]));
    logic signed [49:0] tg_r;
    mos_rshr #(.W(50)) u_rg (.v(tg), .s({1'b0, crom_data[29:24]}), .y(tg_r));
    logic signed [7:0] ny;
    logic signed [15:0] ny16;
    mos_sat #(.IW(50), .OW(8)) u_ns (.v(tg_r), .y(ny));
    mos_sat #(.IW(50), .OW(16)) u_n16 (.v(tg_r), .y(ny16));

    // interpolated LUT (f0[7]): x int16, table knots every 256 codes, slots lid, lid+1
    wire [8:0] ii = 9'($signed(areg[15:8]) + 9'sd128);
    wire [LIDW+7:0] ib = (LIDW+8)'((LIDW+8)'(lid) << 8) + (LIDW+8)'(ii);
    wire signed [25:0] dl = 26'(($signed(lrom_data) - l0) * $signed({1'b0, areg[7:0]}));
    logic signed [25:0] dl_r;
    mos_rshr #(.W(26)) u_ri (.v(dl), .s(7'd8), .y(dl_r));
    wire signed [15:0] lint = 16'(l0 + dl_r);

    // EWMUL datapath (F_RELU = f0[5]: both operands clamped at 0)
    wire signed [15:0] ea = (f0[5] && areg < 0) ? 16'sd0 : areg;
    wire signed [15:0] eb = f0[6] ? 16'sd1 : ((f0[5] && v < 0) ? 16'sd0 : v);      // f0[6]: F_BONE (rescale)
    wire signed [31:0] ab = 32'(ea * eb);
    wire signed [48:0] abm = 49'(ab) * $signed({1'b0, f10[15:0]});
    logic signed [48:0] abm_r;
    mos_rshr #(.W(49)) u_re (.v(abm), .s(f11[6:0]), .y(abm_r));
    logic signed [15:0] ew16;
    logic signed [7:0]  ew8;
    mos_sat #(.IW(49), .OW(16)) u_e16 (.v(abm_r), .y(ew16));
    mos_sat #(.IW(49), .OW(8))  u_e8  (.v(abm_r), .y(ew8));

    always_comb begin
        vm_raddr = '0; vm_we = 1'b0; vm_waddr = '0; vm_wdata = '0;
        lrom_addr = '0; crom_addr = '0;
        case (st)
            S_SS:   vm_raddr = VA'(f2) + VA'(g0) + VA'(i);
            S_EPS:  crom_addr = CAW'(f8) + CAW'(gi);
            S_RSQ:  lrom_addr = {LIDW'(0), m_c[15:8]};
            S_NOUT: begin
                vm_raddr = (f0[8] ? VA'(f3) : VA'(f2)) + VA'(g0) + VA'(i);      // f0[8]: F_AUX numerator
                crom_addr = CAW'(f6) + CAW'(g0) + CAW'(i);
                vm_we = 1'b1; vm_waddr = VA'(f1) + VA'(g0) + VA'(i); vm_wdata = f0[1] ? ny16 : 16'(ny);
            end
            S_LUT: begin
                vm_raddr = VA'(f2) + VA'(i);
                if (f0[7]) lrom_addr = (LIDW+8)'((LIDW+8)'(lid) << 8) + (LIDW+8)'(9'($signed(vm_rdata[15:8]) + 9'sd128));
                else begin
                    lrom_addr = {lid, vm_rdata[7:0]};
                    vm_we = 1'b1; vm_waddr = VA'(f1) + VA'(i); vm_wdata = lrom_data;
                end
            end
            S_LUT2: begin
                lrom_addr = ib + 1'b1;
                vm_we = 1'b1; vm_waddr = VA'(f1) + VA'(i); vm_wdata = lint;
            end
            S_EA:   vm_raddr = VA'(f2) + VA'(i);
            S_EB: begin
                vm_raddr = f0[3] ? VA'(f3) : VA'(f3) + VA'(i);
                vm_we = 1'b1; vm_waddr = VA'(f1) + VA'(i); vm_wdata = f0[1] ? ew16 : 16'(ew8);
            end
            S_ARG:  vm_raddr = VA'(f2) + VA'(i);
            default: ;
        endcase
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= S_IDLE; done <= 1'b0; i <= '0; g0 <= '0; ss <= '0; e <= '0; r <= '0; areg <= '0; best <= '0;
            l0 <= '0; gi <= '0;
            tokout <= '0;
        end else begin
            done <= 1'b0;
            case (st)
                S_IDLE: if (go) begin
                    i <= '0; g0 <= '0;
                    case (op)
                        4'(OP_NORM):   begin ss <= SSW'(f8); gi <= '0; st <= f0[9] ? S_EPS : S_SS; end
                        4'(OP_LUT):    st <= S_LUT;
                        4'(OP_EWMUL):  st <= S_EA;
                        default:       st <= S_ARG;
                    endcase
                end
                S_EPS: begin ss <= SSW'(crom_data); st <= S_SS; end
                S_SS: begin
                    ss <= ss + SSW'(v2);
                    i <= i + 1'b1;
                    if (i == n2 - 1) st <= S_RSQ;
                end
                S_RSQ: begin
                    r <= lrom_data; e <= e_c[5:0]; i <= '0; st <= S_NOUT;
                end
                S_NOUT: begin
                    i <= i + 1'b1;
                    if (i == n2 - 1) begin
                        i <= '0;
                        if (g0 + n2 == n) begin st <= S_IDLE; done <= 1'b1; end
                        else begin g0 <= g0 + n2; ss <= SSW'(f8); gi <= gi + 1'b1; st <= f0[9] ? S_EPS : S_SS; end
                    end
                end
                S_LUT: begin
                    if (f0[7]) begin areg <= v; l0 <= $signed(lrom_data); st <= S_LUT2; end
                    else begin
                        i <= i + 1'b1;
                        if (i == n - 1) begin st <= S_IDLE; done <= 1'b1; end
                    end
                end
                S_LUT2: begin
                    i <= i + 1'b1;
                    if (i == n - 1) begin st <= S_IDLE; done <= 1'b1; end
                    else st <= S_LUT;
                end
                S_EA: begin areg <= v; st <= S_EB; end
                S_EB: begin
                    i <= i + 1'b1;
                    if (i == n - 1) begin st <= S_IDLE; done <= 1'b1; end
                    else st <= S_EA;
                end
                S_ARG: begin
                    if (i == 0 || v > best) begin best <= v; tokout <= TW'(i); end
                    i <= i + 1'b1;
                    if (i == n - 1) begin st <= S_IDLE; done <= 1'b1; end
                end
                default: st <= S_IDLE;
            endcase
        end
    end
endmodule
