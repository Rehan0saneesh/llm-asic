// MATVEC / EMBED unit (isa.py: Chip._matvec, Chip._embed).
// Hardwired weight ROM word = L int4 nibbles (rows rb*L .. rb*L+L-1, column j). One column per cycle: L MACs share
// the activation x[j]; every GS columns each lane's group sum is scaled by its 8-bit k and added to the row
// accumulator; after the last column the L rows are requantized (hardwired M, SH per row) and written back.
module mos_matvec #(
    parameter int VA = 13, parameter int L = 8, parameter int LG = 3, parameter int GS = 32, parameter int GSL = 5,
    parameter int WAW = 16, parameter int KAW = 12, parameter int RQAW = 12, parameter int TW = 6,
    parameter int RW = 16, parameter int CW = 16, parameter int ACCW = 32,
    parameter int XW = 8                               // activation width (8: int8 inputs, 16: int16 inputs)
) (
    input  logic                 clk, rst_n,
    input  logic                 go, embed,
    output logic                 done,
    input  logic [31:0]          f0, f1, f2,          // flags, dst, src
    input  logic [TW-1:0]        tok,
    // tensor descriptor (already resolved for indirection)
    input  logic [WAW-1:0]       t_wbase,
    input  logic [KAW-1:0]       t_kbase,
    input  logic [RQAW-1:0]      t_rqbase,
    input  logic [RW-1:0]        t_rows,
    input  logic [CW-1:0]        t_cols,
    // ROMs
    output logic [WAW-1:0]       w_addr,
    input  logic [4*L-1:0]       w_data,
    output logic [KAW-1:0]       k_addr,
    input  logic [8*L-1:0]       k_data,
    output logic [RQAW-1:0]      rq_addr,
    input  logic [21:0]          rq_data,             // {SH[5:0], M[15:0]}
    // VMEM
    output logic [VA-1:0]        vm_raddr,
    input  logic signed [15:0]   vm_rdata,
    output logic                 vm_we,
    output logic [VA-1:0]        vm_waddr,
    output logic signed [15:0]   vm_wdata
);
    localparam int GW = 4 + XW + GSL + 1;             // group partial sum width
    localparam int PW = ACCW + 17;                    // requant product width
    localparam int S_IDLE = 0, S_COL = 1, S_WB = 2, S_EMB = 3;
    logic [1:0] st;
    logic [CW-1:0] j;
    logic [GSL-1:0] gcnt;
    logic [RW-1:0] row0, rowi;
    logic [LG-1:0] lane;
    logic [L-1:0][GW-1:0]   gacc;                   // packed arrays: plain vectors for every tool
    logic [L-1:0][ACCW-1:0] acc;
    logic [WAW-1:0] waddr;
    logic [KAW-1:0] kaddr;

    wire acc_mode = f0[0];
    wire ow16     = f0[1];
    wire signed [XW-1:0] x = vm_rdata[XW-1:0];
    wire last_g = (gcnt == GSL'(GS - 1));

    // per-lane MAC datapath
    logic [L-1:0][GW-1:0]   gsum;
    logic [L-1:0][ACCW-1:0] gk;
    always_comb begin
        for (int l = 0; l < L; l++) begin
            gsum[l] = $signed(gacc[l]) + GW'($signed(w_data[4*l +: 4]) * x);
            gk[l]   = ACCW'($signed(gsum[l]) * $signed({1'b0, k_data[8*l +: 8]}));
        end
    end

    // writeback / embed requant datapath
    wire [15:0] rq_m  = rq_data[15:0];
    wire [5:0]  rq_sh = rq_data[21:16];
    wire [RW-1:0] row = row0 + RW'(lane);
    logic signed [ACCW-1:0] wb_acc;
    logic signed [PW-1:0] prod, rq_y;
    logic signed [15:0] y16, y8x, sum16;
    logic signed [7:0]  y8;
    logic signed [16:0] accsum;
    wire [LG-1:0] elane = tok[LG-1:0];
    wire signed [12:0] eqk = $signed(w_data[4*elane +: 4]) * $signed({1'b0, k_data[8*elane +: 8]});
    always_comb begin
        wb_acc = (st == S_EMB) ? ACCW'(eqk) : $signed(acc[lane]);
        prod   = PW'(wb_acc) * $signed({1'b0, rq_m});
    end
    mos_rshr #(.W(PW)) u_rs (.v(prod), .s({1'b0, rq_sh}), .y(rq_y));
    mos_sat  #(.IW(PW), .OW(16)) u_s16 (.v(rq_y), .y(y16));
    mos_sat  #(.IW(PW), .OW(8))  u_s8  (.v(rq_y), .y(y8));
    assign accsum = 17'(vm_rdata) + 17'(y16);
    mos_sat  #(.IW(17), .OW(16)) u_sa (.v(accsum), .y(sum16));

    // address generation
    always_comb begin
        w_addr   = waddr;
        k_addr   = kaddr;
        rq_addr  = (st == S_EMB) ? t_rqbase + RQAW'(tok) : t_rqbase + RQAW'(row);
        vm_raddr = (st == S_WB) ? VA'(f1) + VA'(row) : VA'(f2) + VA'(j);
        vm_we    = 1'b0;
        vm_waddr = VA'(f1) + ((st == S_EMB) ? VA'(j) : VA'(row));
        vm_wdata = '0;
        if (st == S_WB && row < t_rows) begin
            vm_we    = 1'b1;
            vm_wdata = acc_mode ? sum16 : (ow16 ? y16 : 16'(y8));
        end
        if (st == S_EMB) begin
            vm_we    = 1'b1;
            vm_wdata = y16;
        end
    end

    wire [RW-1:0] erb = RW'(tok >> LG);
    wire [CW-GSL-1:0] ng = t_cols[CW-1:GSL];

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= S_IDLE; done <= 1'b0; j <= '0; gcnt <= '0; row0 <= '0; lane <= '0; waddr <= '0; kaddr <= '0;
            gacc <= '0; acc <= '0;
        end else begin
            done <= 1'b0;
            case (st)
                S_IDLE: if (go) begin
                    j <= '0; gcnt <= '0; row0 <= '0; lane <= '0;
                    gacc <= '0; acc <= '0;
                    if (embed) begin
                        waddr <= t_wbase + WAW'(erb * t_cols);
                        kaddr <= t_kbase + KAW'(erb * ng);
                        st <= S_EMB;
                    end else begin
                        waddr <= t_wbase; kaddr <= t_kbase; st <= S_COL;
                    end
                end
                S_COL: begin
                    for (int l = 0; l < L; l++) begin
                        if (last_g) begin
                            acc[l]  <= $signed(acc[l]) + $signed(gk[l]);
                            gacc[l] <= '0;
                        end else gacc[l] <= gsum[l];
                    end
                    gcnt  <= last_g ? '0 : gcnt + 1'b1;
                    kaddr <= last_g ? kaddr + 1'b1 : kaddr;
                    waddr <= waddr + 1'b1;
                    j     <= j + 1'b1;
                    if (j == t_cols - 1) begin st <= S_WB; lane <= '0; end
                end
                S_WB: begin
                    lane <= lane + 1'b1;
                    if (lane == LG'(L - 1) || row == t_rows - 1) begin
                        if (row0 + RW'(L) < t_rows) begin
                            row0 <= row0 + RW'(L); j <= '0; gcnt <= '0; lane <= '0;
                            gacc <= '0; acc <= '0;
                            st <= S_COL;
                        end else begin st <= S_IDLE; done <= 1'b1; end
                    end
                end
                S_EMB: begin
                    waddr <= waddr + 1'b1;
                    gcnt  <= last_g ? '0 : gcnt + 1'b1;
                    kaddr <= last_g ? kaddr + 1'b1 : kaddr;
                    j     <= j + 1'b1;
                    if (j == t_cols - 1) begin st <= S_IDLE; done <= 1'b1; end
                end
                default: st <= S_IDLE;
            endcase
        end
    end
endmodule
