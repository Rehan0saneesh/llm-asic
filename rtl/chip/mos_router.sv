// ROUTER unit: sigmoid MoE router with correction bias, top-k (first max wins ties), optional normalisation and
// routed scaling (isa.py: Chip._router). Writes int8 expert weights to VMEM and the chosen experts to eidx[].
module mos_router #(
    parameter int VA = 13, parameter int LIDW = 8, parameter int CAW = 12, parameter int NEMAX = 4,
    parameter int NEL = 2, parameter int TOPK = 2, parameter int TKL = 1,
    parameter int PIPE = 0,              // 1: LROM output registered before the score add (S_SC -> S_SCA)
    parameter int INTERP = 1             // 0: no interpolated-LUT support (the image never sets f0[7])
) (
    input  logic               clk, rst_n,
    input  logic               go,
    output logic               done,
    input  logic [31:0]        f0, f1, f2, f3, f4, f5, f6, f7, f8,
    output logic [LIDW+7:0]    lrom_addr,
    input  logic [15:0]        lrom_data,
    output logic [CAW-1:0]     crom_addr,
    input  logic signed [31:0] crom_data,
    output logic [VA-1:0]      vm_raddr,
    input  logic signed [15:0] vm_rdata,
    output logic               vm_we,
    output logic [VA-1:0]      vm_waddr,
    output logic signed [15:0] vm_wdata,
    output logic [TOPK-1:0][NEL-1:0] eidx
);
    localparam int SW = 16 + TKL + 1;
    localparam int S_IDLE = 0, S_SC = 1, S_TK = 2, S_NR = 3, S_W = 4, S_SC2 = 5, S_SC3 = 6, S_SCA = 7;
    logic [2:0] st;
    logic [15:0] e, j;
    logic [NEMAX-1:0][15:0] scr;
    logic [NEMAX-1:0][33:0] chr;
    logic [NEMAX-1:0] sel;
    logic [TOPK-1:0][15:0] scsel;
    logic have;
    logic [NEL-1:0] best;
    logic signed [33:0] bestv;
    logic [15:0] r;
    logic signed [7:0] shn;
    logic signed [15:0] lg;
    logic [15:0] l0, l1, scd;
    wire ip = (INTERP != 0) & f0[7];
    wire [LIDW+7:0] ib = (LIDW+8)'((LIDW+8)'(f5[LIDW-1:0]) << 8) + (LIDW+8)'(9'($signed(lg[15:8]) + 9'sd128));
    wire [15:0] l1v = (PIPE != 0) ? l1 : lrom_data;
    wire signed [25:0] dl = 26'(($signed({1'b0, l1v}) - $signed({1'b0, l0})) * $signed({1'b0, lg[7:0]}));
    logic signed [25:0] dl_r;
    mos_rshr #(.W(26)) u_ri (.v(dl), .s(7'd8), .y(dl_r));
    wire [15:0] lint = 16'($signed({1'b0, l0}) + dl_r);
    wire [15:0] sc_in = (PIPE != 0) ? scd : ((INTERP != 0 && st == S_SC2) ? lint : lrom_data);

    wire [15:0] ne = f3[15:0], k = f4[15:0];
    wire normtopk = f0[4];

    // top-k scan
    wire cand = !sel[e[NEL-1:0]] && (!have || $signed(chr[e[NEL-1:0]]) > bestv);
    wire [NEL-1:0] best_n = cand ? e[NEL-1:0] : best;

    // normalisation
    logic [SW-1:0] S;
    always_comb begin
        S = '0;
        for (int q = 0; q < TOPK; q++) if (16'(q) < k) S = S + SW'(scsel[q]);
        if (S == 0) S = 1;
    end
    logic [6:0] sbl;
    mos_bitlen #(.W(SW), .OW(7)) u_bl (.v(S), .n(sbl));
    wire signed [7:0] shn_c = $signed({1'b0, sbl}) - 8'sd8;
    wire [SW+7:0] m_c = (shn_c >= 0) ? (SW+8)'(S >> shn_c) : ((SW+8)'(S) << (-shn_c));

    // weight datapath
    wire [15:0] sc = scsel[j[TKL-1:0]];
    wire signed [42:0] scr8 = 43'($signed({1'b0, sc}) * $signed({1'b0, r})) <<< 8;
    logic signed [42:0] t_r;
    mos_rshr #(.W(43)) u_rt (.v(scr8), .s(7'(shn + 8'sd8)), .y(t_r));
    wire signed [42:0] tsel = normtopk ? t_r : 43'($signed({1'b0, sc}));
    wire signed [59:0] tm = 60'(tsel) * $signed({1'b0, f7[15:0]});
    logic signed [59:0] tm_r;
    mos_rshr #(.W(60)) u_rw (.v(tm), .s(f8[6:0]), .y(tm_r));
    logic signed [7:0] w8;
    logic signed [15:0] w16;
    mos_sat #(.IW(60), .OW(8)) u_sw (.v(tm_r), .y(w8));
    mos_sat #(.IW(60), .OW(16)) u_sw16 (.v(tm_r), .y(w16));

    always_comb begin
        vm_raddr = '0; vm_we = 1'b0; vm_waddr = '0; vm_wdata = '0; crom_addr = '0; lrom_addr = '0;
        case (st)
            S_SC: begin
                vm_raddr = VA'(f2) + VA'(e);
                lrom_addr = ip ? (LIDW+8)'((LIDW+8)'(f5[LIDW-1:0]) << 8) + (LIDW+8)'(9'($signed(vm_rdata[15:8]) + 9'sd128))
                               : {LIDW'(f5), vm_rdata[7:0]};
                crom_addr = CAW'(f6) + CAW'(e);
            end
            S_SC2: begin lrom_addr = ib + 1'b1; crom_addr = CAW'(f6) + CAW'(e); end
            S_SCA: crom_addr = CAW'(f6) + CAW'(e);
            S_NR: lrom_addr = {LIDW'(2), m_c[7:0]};
            S_W: begin vm_we = 1'b1; vm_waddr = VA'(f1) + VA'(j); vm_wdata = f0[1] ? w16 : 16'(w8); end
            default: ;
        endcase
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= S_IDLE; done <= 1'b0; e <= '0; j <= '0; sel <= '0; have <= 1'b0; best <= '0; bestv <= '0;
            r <= '0; shn <= '0; lg <= '0; l0 <= '0; l1 <= '0; scd <= '0;
            scr <= '0; chr <= '0; scsel <= '0; eidx <= '0;
        end else begin
            done <= 1'b0;
            case (st)
                S_IDLE: if (go) begin e <= '0; j <= '0; sel <= '0; have <= 1'b0; st <= S_SC; end
                S_SC: begin
                    if (ip) begin lg <= vm_rdata; l0 <= lrom_data; st <= S_SC2; end
                    else if (PIPE != 0) begin scd <= lrom_data; st <= S_SCA; end
                    else begin
                        scr[e[NEL-1:0]] <= sc_in;
                        chr[e[NEL-1:0]] <= 34'($signed({1'b0, sc_in})) + 34'(crom_data);
                        e <= e + 1'b1;
                        if (e == ne - 1) begin e <= '0; st <= S_TK; end
                    end
                end
                S_SC2: if (PIPE != 0) begin l1 <= lrom_data; st <= S_SC3; end
                else begin
                    scr[e[NEL-1:0]] <= sc_in;
                    chr[e[NEL-1:0]] <= 34'($signed({1'b0, sc_in})) + 34'(crom_data);
                    e <= e + 1'b1;
                    if (e == ne - 1) begin e <= '0; st <= S_TK; end
                    else st <= S_SC;
                end
                S_SC3: begin scd <= lint; st <= S_SCA; end
                S_SCA: begin
                    scr[e[NEL-1:0]] <= sc_in;
                    chr[e[NEL-1:0]] <= 34'($signed({1'b0, sc_in})) + 34'(crom_data);
                    e <= e + 1'b1;
                    if (e == ne - 1) begin e <= '0; st <= S_TK; end
                    else st <= S_SC;
                end
                S_TK: begin
                    if (cand) begin have <= 1'b1; best <= e[NEL-1:0]; bestv <= $signed(chr[e[NEL-1:0]]); end
                    e <= e + 1'b1;
                    if (e == ne - 1) begin
                        eidx[j[TKL-1:0]] <= best_n;
                        scsel[j[TKL-1:0]] <= scr[best_n];
                        sel[best_n] <= 1'b1;
                        have <= 1'b0; e <= '0;
                        j <= j + 1'b1;
                        if (j == k - 1) begin j <= '0; st <= S_NR; end
                    end
                end
                S_NR: begin r <= lrom_data; shn <= shn_c; st <= S_W; end
                S_W: begin
                    j <= j + 1'b1;
                    if (j == k - 1) begin st <= S_IDLE; done <= 1'b1; end
                end
                default: st <= S_IDLE;
            endcase
        end
    end
endmodule
