// MoS chip top: microcode sequencer + VMEM + execution units + hardwired ROMs (generated: gen/mos_chip_rom.sv).
// One run of the microcode = one token: give tok_in + start, wait for done, read tok_out (argmax next token).
// seq_reset clears all of VMEM (SSM states, conv history, KV cache) and the position counter.
//
// Parameters come from gen/mos_chip_cfg.svh, written by rtl/chip/gen_chip.py for a compiled model image.
//
// VM_SRAM = 0: VMEM is flops with a combinational read, and everything runs on clk (one unit step per clk).
// VM_SRAM = 1: VMEM is synchronous SRAM macros (sky130/mos_vmem_sram.sv). The sequencer and units run on gclk,
//   which passes every second clk edge, so one unit step = two clk cycles. In cycle A the SRAM latches the read
//   address; in cycle B the read data is valid, the units consume it, and the SRAM latches the write at the end of B.
//   Unit RTL is unchanged and results are bit-identical; clk cycles per token double. start / seq_reset / tok_in
//   are held until the next unit step, and done / dbg_ins_done are one clk wide.
// VM_SRAM = 2: as 1, but one unit step = three clk cycles (A, B, C) and the SRAM read data is registered at the end
//   of B. Logic fed by read data then gets a full clock period (C) instead of the half period after the macro's
//   falling-edge output, which roughly doubles the usable clock; clk cycles per token are 3x the flop build.
// PIPE = 1: extra pipeline registers on the longest unit paths (NORM output, LUT write, router score, sampled
//   ARGMAX; interpolated-LUT logic dropped unless the image is int16/act16). ~+5% clocks per token for a shorter
//   clock period; see mos_vec.sv / mos_router.sv.
module mos_chip #(
    parameter int VM_SRAM = 0,
    parameter int PIPE = 0
) (
    input  logic          clk,
    input  logic          rst_n,
    input  logic          start,        // pulse: process tok_in
    input  logic          seq_reset,    // pulse: clear state (new sequence)
    input  logic [31:0]   tok_in,
    input  logic [7:0]    temp,         // sampling temperature tq = T * 16 (0 = greedy); used if the image has a sampler
    output logic          busy,
    output logic          done,         // pulse: tok_out valid
    output logic [31:0]   tok_out,
    output logic [15:0]   pos,
    // debug / verification taps
    output logic [15:0]   dbg_pc,
    output logic          dbg_ins_done
);
`include "mos_chip_cfg.svh"

    // ---------------- microcode ----------------
    logic [PCW-1:0] pc;
    logic [3:0] op;
    logic [NF*32-1:0] fl;
    mos_prog u_prog (.pc(pc), .op(op), .f(fl));
    wire [31:0] f0 = fl[0*32 +: 32], f1 = fl[1*32 +: 32], f2 = fl[2*32 +: 32], f3 = fl[3*32 +: 32];
    wire [31:0] f4 = fl[4*32 +: 32], f5 = fl[5*32 +: 32], f6 = fl[6*32 +: 32], f7 = fl[7*32 +: 32];
    wire [31:0] f8 = fl[8*32 +: 32], f9 = fl[9*32 +: 32], f10 = fl[10*32 +: 32], f11 = fl[11*32 +: 32];
    wire [31:0] f12 = fl[12*32 +: 32], f13 = fl[13*32 +: 32], f14 = fl[14*32 +: 32], f15 = fl[15*32 +: 32];

    localparam int OP_END = 0, OP_MATVEC = 1, OP_EMBED = 2, OP_NORM = 3, OP_LUT = 4, OP_EWMUL = 5, OP_CONV = 6,
                   OP_SSM = 7, OP_ATTN = 8, OP_ROUTER = 9, OP_ARGMAX = 10;

    // ---------------- sequencer ----------------
    localparam int Q_IDLE = 0, Q_FETCH = 1, Q_WAIT = 2, Q_CLR = 3;
    logic [1:0] q;
    logic [31:0] tok;
    logic [VA-1:0] clr_a;
    logic go;
    logic u_done;
    logic [TOPK-1:0][NEL-1:0] eidx;

    // ---------------- clocking (see VM_SRAM above) ----------------
    // ph: last clk cycle of a unit step (the gclk edge ends it); pa: first cycle (A, SRAM read address latched);
    // pb: cycle B (VM_SRAM = 2: read data registered at its end)
    logic ph, pa, pb, gclk;
    logic start_e, seqrst_e, done_r;
    logic pend;                             // a host command is held, waiting for the next gclk edge
    logic [31:0] tok_e;
    if (VM_SRAM != 0) begin : g_ph
        if (VM_SRAM == 2) begin : g_ph3
            logic [1:0] st;
            always_ff @(posedge clk or negedge rst_n)
                if (!rst_n) st <= 2'd0; else st <= (st == 2'd2) ? 2'd0 : st + 2'd1;
            assign pa = st == 2'd0;
            assign pb = st == 2'd1;
            assign ph = st == 2'd2;
        end else begin : g_ph2
            logic p;
            always_ff @(posedge clk or negedge rst_n)
                if (!rst_n) p <= 1'b0; else p <= ~p;
            assign ph = p;
            assign pa = ~p;
            assign pb = p;
        end
        mos_icg u_icg (.clk, .en(ph), .gclk);
        // hold host pulses (1 clk wide) until the next gclk edge
        logic start_q, rst_q;
        logic [31:0] tok_q;
        always_ff @(posedge clk or negedge rst_n)
            if (!rst_n) begin start_q <= 1'b0; rst_q <= 1'b0; tok_q <= '0; end
            else begin
                if (start) tok_q <= tok_in;
                start_q <= ph ? 1'b0 : (start_q | start);
                rst_q   <= ph ? 1'b0 : (rst_q | seq_reset);
            end
        assign start_e = start | start_q;
        assign seqrst_e = seq_reset | rst_q;
        assign tok_e = start ? tok_in : tok_q;
        assign pend = start_q | rst_q;
        assign done = done_r & pa;          // done_r lasts one whole step: report it in A only
    end else begin : g_noph
        assign ph = 1'b1;
        assign pa = 1'b1;
        assign pb = 1'b1;
        assign gclk = clk;
        assign start_e = start;
        assign seqrst_e = seq_reset;
        assign tok_e = tok_in;
        assign pend = 1'b0;
        assign done = done_r;
    end

    always_ff @(posedge gclk or negedge rst_n) begin
        if (!rst_n) begin
            q <= Q_IDLE; pc <= '0; tok <= '0; pos <= '0; done_r <= 1'b0; go <= 1'b0; clr_a <= '0;
        end else begin
            done_r <= 1'b0; go <= 1'b0;
            case (q)
                Q_IDLE: begin
                    if (seqrst_e) begin q <= Q_CLR; clr_a <= '0; pos <= '0; end
                    else if (start_e) begin tok <= tok_e; pc <= '0; q <= Q_FETCH; end
                end
                Q_FETCH: begin
                    if (op == 4'(OP_END)) begin pos <= pos + 1'b1; done_r <= 1'b1; q <= Q_IDLE; end
                    else begin go <= 1'b1; q <= Q_WAIT; end
                end
                Q_WAIT: if (u_done) begin pc <= pc + 1'b1; q <= Q_FETCH; end
                Q_CLR: begin
                    clr_a <= clr_a + 1'b1;
                    if (clr_a == VA'(VM_WORDS - 1)) q <= Q_IDLE;
                end
                default: q <= Q_IDLE;
            endcase
        end
    end
    assign busy = (q != Q_IDLE) | pend;   // pend: so a host never sees 'idle' between a command and its effect
    assign dbg_pc = 16'(pc);
    assign dbg_ins_done = u_done & ph;     // ph = 1 without VM_SRAM; in the last cycle of the step with it

    // ---------------- VMEM: 16-bit words [0, R8), 8-bit words [R8, VM_WORDS) ----------------
    logic [VA-1:0] vm_raddr, vm_waddr;
    logic vm_we;
    logic signed [15:0] vm_rdata, vm_wdata;
    wire          w_en = (q == Q_CLR) | vm_we;
    wire [VA-1:0] w_a  = (q == Q_CLR) ? clr_a : vm_waddr;
    wire [15:0]   w_d  = (q == Q_CLR) ? 16'd0 : vm_wdata;
    if (VM_SRAM != 0) begin : g_vm
        mos_vmem_sram #(.VA(VA), .VM_WORDS(VM_WORDS), .R8(R8), .RDREG(VM_SRAM == 2)) u_vm (
            .clk, .ph, .pa, .pb, .raddr(vm_raddr), .rdata(vm_rdata), .we(w_en), .waddr(w_a), .wdata(w_d));
    end else begin : g_vm
        logic [15:0] vm16 [R8];
        logic [7:0]  vm8  [VM_WORDS - R8];
        always_comb begin
            if (vm_raddr < VA'(R8)) vm_rdata = vm16[vm_raddr];
            else                     vm_rdata = {{8{vm8[vm_raddr - VA'(R8)][7]}}, vm8[vm_raddr - VA'(R8)]};
        end
        always_ff @(posedge clk) begin
            if (w_en) begin
                if (w_a < VA'(R8)) vm16[w_a] <= w_d;
                else               vm8[w_a - VA'(R8)] <= w_d[7:0];
            end
        end
    end

    // ---------------- ROMs ----------------
    // indirection (MoE expert slot): tid/lut += eidx[f14] * f15
    wire [NEL-1:0] ei = eidx[f14[TKL-1:0]];
    wire [TIDW-1:0] tid = f0[2] ? TIDW'(f3) + TIDW'(ei) * TIDW'(f15) : TIDW'(f3);
    wire [LIDW-1:0] lid = f0[2] ? LIDW'(f9) + LIDW'(ei) * LIDW'(f15) : LIDW'(f9);
    logic [WAW-1:0] t_wbase; logic [KAW-1:0] t_kbase; logic [RQAW-1:0] t_rqbase;
    logic [RWW-1:0] t_rows; logic [CWW-1:0] t_cols;
    mos_tdesc u_td (.tid(tid), .wbase(t_wbase), .kbase(t_kbase), .rqbase(t_rqbase), .rows(t_rows), .cols(t_cols));
    logic [WAW-1:0] w_addr; logic [4*LANES-1:0] w_data;
    logic [KAW-1:0] k_addr; logic [8*LANES-1:0] k_data;
    logic [RQAW-1:0] rq_addr; logic [21:0] rq_data;
    mos_wrom  u_wrom (.a(w_addr), .d(w_data));
    mos_krom  u_krom (.a(k_addr), .d(k_data));
    mos_rqrom u_rq   (.a(rq_addr), .d(rq_data));
    logic [LIDW+7:0] lrom_addr; logic [15:0] lrom_data;
    logic [CAW-1:0] crom_addr; logic signed [31:0] crom_data;
    mos_lrom u_lrom (.a(lrom_addr), .d(lrom_data));
    mos_crom u_crom (.a(crom_addr), .d(crom_data));

    // ---------------- units ----------------
    wire is_mv = (op == 4'(OP_MATVEC)) | (op == 4'(OP_EMBED));
    wire is_vec = (op == 4'(OP_NORM)) | (op == 4'(OP_LUT)) | (op == 4'(OP_EWMUL)) | (op == 4'(OP_ARGMAX));
    wire is_conv = op == 4'(OP_CONV), is_ssm = op == 4'(OP_SSM), is_attn = op == 4'(OP_ATTN),
         is_rt = op == 4'(OP_ROUTER);

    logic d_mv, d_vec, d_conv, d_ssm, d_attn, d_rt;
    logic [VA-1:0] ra_mv, ra_vec, ra_conv, ra_ssm, ra_attn, ra_rt, wa_mv, wa_vec, wa_conv, wa_ssm, wa_attn, wa_rt;
    logic we_mv, we_vec, we_conv, we_ssm, we_attn, we_rt;
    logic signed [15:0] wd_mv, wd_vec, wd_conv, wd_ssm, wd_attn, wd_rt;
    logic [LIDW+7:0] la_vec, la_ssm, la_attn, la_rt;
    logic [CAW-1:0] ca_vec, ca_conv, ca_ssm, ca_rt;
    logic [31:0] tokout_w;

    mos_matvec #(.VA(VA), .L(LANES), .LG(LANESL), .GS(GS), .GSL(GSL), .WAW(WAW), .KAW(KAW), .RQAW(RQAW),
                 .TW(32), .RW(RWW), .CW(CWW), .ACCW(ACCW), .XW(XW)) u_mv (
        .clk(gclk), .rst_n, .go(go & is_mv), .embed(op == 4'(OP_EMBED)), .done(d_mv), .f0, .f1, .f2, .tok,
        .t_wbase, .t_kbase, .t_rqbase, .t_rows, .t_cols, .w_addr, .w_data, .k_addr, .k_data, .rq_addr, .rq_data,
        .vm_raddr(ra_mv), .vm_rdata, .vm_we(we_mv), .vm_waddr(wa_mv), .vm_wdata(wd_mv));

    mos_vec #(.VA(VA), .LIDW(LIDW), .CAW(CAW), .TW(32), .SAMPLE(SAMPLE), .PIPE(PIPE),
              .INTERP(PIPE == 0 || XW == 16)) u_vec (
        .clk(gclk), .rst_n, .go(go & is_vec), .op, .done(d_vec), .f0, .f1, .f2, .f3, .f4, .f5, .f6, .f7, .f8, .f10, .f11,
        .lid, .lrom_addr(la_vec), .lrom_data, .crom_addr(ca_vec), .crom_data,
        .vm_raddr(ra_vec), .vm_rdata, .vm_we(we_vec), .vm_waddr(wa_vec), .vm_wdata(wd_vec), .tokout(tokout_w),
        .temp, .lfsr_clr(q == Q_CLR));

    mos_conv #(.VA(VA), .CAW(CAW)) u_conv (
        .clk(gclk), .rst_n, .go(go & is_conv), .done(d_conv), .f0, .f1, .f2, .f3, .f4, .f6,
        .crom_addr(ca_conv), .crom_data,
        .vm_raddr(ra_conv), .vm_rdata, .vm_we(we_conv), .vm_waddr(wa_conv), .vm_wdata(wd_conv));

    mos_ssm #(.VA(VA), .LIDW(LIDW), .CAW(CAW)) u_ssm (
        .clk(gclk), .rst_n, .go(go & is_ssm), .done(d_ssm), .f0, .f1, .f2, .f3, .f4, .f5, .f6, .f7, .f8, .f9, .f10, .f11, .f12,
        .f13, .f14, .f15, .lrom_addr(la_ssm), .lrom_data, .crom_addr(ca_ssm), .crom_data,
        .vm_raddr(ra_ssm), .vm_rdata, .vm_we(we_ssm), .vm_waddr(wa_ssm), .vm_wdata(wd_ssm));

    mos_attn #(.VA(VA), .LIDW(LIDW), .HDMAX(HDMAX), .HDL(HDL), .TWL(TWL), .PW(16)) u_attn (
        .clk(gclk), .rst_n, .go(go & is_attn), .done(d_attn), .f0, .f1, .f2, .f3, .f4, .f5, .f6, .f7, .f8, .f9, .f10, .f11,
        .f12, .f13, .f14, .f15, .pos, .lrom_addr(la_attn), .lrom_data,
        .vm_raddr(ra_attn), .vm_rdata, .vm_we(we_attn), .vm_waddr(wa_attn), .vm_wdata(wd_attn));

    mos_router #(.VA(VA), .LIDW(LIDW), .CAW(CAW), .NEMAX(NEMAX), .NEL(NEL), .TOPK(TOPK), .TKL(TKL),
                 .PIPE(PIPE), .INTERP(PIPE == 0 || XW == 16)) u_rt (
        .clk(gclk), .rst_n, .go(go & is_rt), .done(d_rt), .f0, .f1, .f2, .f3, .f4, .f5, .f6, .f7, .f8,
        .lrom_addr(la_rt), .lrom_data, .crom_addr(ca_rt), .crom_data,
        .vm_raddr(ra_rt), .vm_rdata, .vm_we(we_rt), .vm_waddr(wa_rt), .vm_wdata(wd_rt), .eidx);

    assign u_done = d_mv | d_vec | d_conv | d_ssm | d_attn | d_rt;
    assign tok_out = tokout_w;

    always_comb begin
        vm_raddr = ra_mv; vm_we = we_mv; vm_waddr = wa_mv; vm_wdata = wd_mv; lrom_addr = la_vec; crom_addr = ca_vec;
        if (is_vec)  begin vm_raddr = ra_vec;  vm_we = we_vec;  vm_waddr = wa_vec;  vm_wdata = wd_vec;  end
        if (is_conv) begin vm_raddr = ra_conv; vm_we = we_conv; vm_waddr = wa_conv; vm_wdata = wd_conv; crom_addr = ca_conv; end
        if (is_ssm)  begin vm_raddr = ra_ssm;  vm_we = we_ssm;  vm_waddr = wa_ssm;  vm_wdata = wd_ssm;
                           lrom_addr = la_ssm; crom_addr = ca_ssm; end
        if (is_attn) begin vm_raddr = ra_attn; vm_we = we_attn; vm_waddr = wa_attn; vm_wdata = wd_attn;
                           lrom_addr = la_attn; end
        if (is_rt)   begin vm_raddr = ra_rt;   vm_we = we_rt;   vm_waddr = wa_rt;   vm_wdata = wd_rt;
                           lrom_addr = la_rt; crom_addr = ca_rt; end
        if (q != Q_WAIT && q != Q_FETCH) vm_we = 1'b0;
    end
endmodule
