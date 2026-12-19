// Caravel (ChipFoundry SKY130 shuttle) user-project core for the MoS chip. VMEM is in 5 OpenRAM SRAM macros
// (mos_chip VM_SRAM = 2): one unit step = 3 clocks with registered SRAM read data, ~69k clocks per token.
// (VM_SRAM = 1, the first routed layout: 2 clocks per step, ~46k clocks per token, but read data gets half a clock.)
// Two ways to drive it:
//  * Wishbone (from the Caravel management RISC-V, base 0x3000_0000):
//      0x00 W  TOK_IN[15:0]     write = feed one token (ignored while busy)
//      0x04 W  CTRL bit0        1 = sequence reset (clear SSM states, conv history, KV cache, position)
//      0x08 R  STATUS           {POS[15:0], 13'b0, gpio_mode, done_sticky, busy}  (read clears done_sticky)
//      0x0C R  TOK_OUT[15:0]    next token of the last fed token (argmax, or sampled if TEMP != 0)
//      0x10 RW TEMP[7:0]        sampling temperature tq = T * 16, 0 = greedy (only if the image has the sampler,
//                               isa.add_sampler -> gen SAMPLE = 1; otherwise reads 0 and the logic is absent)
//  * GPIO (standalone, e.g. from a microcontroller), enabled when io[25] = 1:
//      in : io[13:8] token, io[14] start (rising edge), io[15] seq reset (rising edge),
//           io[29:26] temperature (tq = io[29:26] * 4, T = 0 .. 3.75; pulled down = greedy)
//      out: io[21:16] next token, io[22] busy, io[23] done (toggles once per token)
module mos_caravel_core #(
    parameter int VM_SRAM = 2,
    parameter int PIPE = 0                       // mos_chip PIPE (the routed layout: 0)
) (
    input  logic        wb_clk_i,
    input  logic        wb_rst_i,
    input  logic        wbs_stb_i,
    input  logic        wbs_cyc_i,
    input  logic        wbs_we_i,
    input  logic [3:0]  wbs_sel_i,
    input  logic [31:0] wbs_dat_i,
    input  logic [31:0] wbs_adr_i,
    output logic        wbs_ack_o,
    output logic [31:0] wbs_dat_o,
    input  logic [37:0] io_in,
    output logic [37:0] io_out,
    output logic [37:0] io_oeb,
    output logic [2:0]  irq
);
`include "mos_chip_cfg.svh"                  // SAMPLE = 1 if the model image has the sampler (temperature logic)
    wire clk = wb_clk_i;
    logic rst_n, rst_s;
    always_ff @(posedge clk or posedge wb_rst_i)
        if (wb_rst_i) begin rst_s <= 1'b0; rst_n <= 1'b0; end
        else begin rst_s <= 1'b1; rst_n <= rst_s; end

    // GPIO synchronisers
    logic [2:0] s_start, s_rst;
    logic [5:0] s_tok;
    logic [3:0] s_temp;
    logic gpio_mode;
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) begin s_start <= '0; s_rst <= '0; s_tok <= '0; s_temp <= '0; gpio_mode <= 1'b0; end
        else begin
            s_temp  <= SAMPLE ? io_in[29:26] : 4'd0;
            s_start <= {s_start[1:0], io_in[14]};
            s_rst   <= {s_rst[1:0], io_in[15]};
            s_tok   <= io_in[13:8];
            gpio_mode <= io_in[25];
        end
    wire g_start = gpio_mode & s_start[1] & ~s_start[2];
    wire g_rst   = gpio_mode & s_rst[1] & ~s_rst[2];

    // wishbone
    wire wb_acc = wbs_stb_i & wbs_cyc_i & ~wbs_ack_o;
    wire wb_wr  = wb_acc & wbs_we_i;
    wire w_tok  = wb_wr & (wbs_adr_i[7:0] == 8'h00);
    wire w_ctl  = wb_wr & (wbs_adr_i[7:0] == 8'h04) & wbs_dat_i[0];
    wire w_temp = wb_wr & (wbs_adr_i[7:0] == 8'h10);
    logic [7:0] wb_temp, temp;
    if (SAMPLE) begin : g_temp
        always_ff @(posedge clk or negedge rst_n)
            if (!rst_n) wb_temp <= '0;
            else if (w_temp) wb_temp <= wbs_dat_i[7:0];
        assign temp = gpio_mode ? {2'b00, s_temp, 2'b00} : wb_temp;
    end else begin : g_notemp
        assign wb_temp = '0; assign temp = '0;
    end

    logic busy, done, start, seq_reset, done_sticky, done_tog;
    logic [31:0] tok_in, tok_out;
    logic [15:0] pos;
    always_comb begin
        start = 1'b0; seq_reset = 1'b0; tok_in = '0;
        if (gpio_mode) begin start = g_start; seq_reset = g_rst; tok_in = {26'd0, s_tok}; end
        else begin start = w_tok; seq_reset = w_ctl; tok_in = wbs_dat_i; end
    end

    mos_chip #(.VM_SRAM(VM_SRAM), .PIPE(PIPE)) u_chip (.clk, .rst_n, .start(start & ~busy), .seq_reset(seq_reset & ~busy), .tok_in, .temp, .busy, .done,
                     .tok_out, .pos, .dbg_pc(), .dbg_ins_done());

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin wbs_ack_o <= 1'b0; wbs_dat_o <= '0; done_sticky <= 1'b0; done_tog <= 1'b0; end
        else begin
            wbs_ack_o <= wb_acc;
            if (done) begin done_sticky <= 1'b1; done_tog <= ~done_tog; end
            if (wb_acc & ~wbs_we_i) begin
                case (wbs_adr_i[7:0])
                    8'h08: begin wbs_dat_o <= {pos, 13'd0, gpio_mode, done_sticky, busy}; done_sticky <= done; end
                    8'h0C: wbs_dat_o <= tok_out;
                    8'h10: wbs_dat_o <= {24'd0, wb_temp};
                    default: wbs_dat_o <= 32'd0;
                endcase
            end
        end
    end

    always_comb begin
        io_out = '0;
        io_out[21:16] = tok_out[5:0];
        io_out[22] = busy;
        io_out[23] = done_tog;
        io_oeb = '1;                       // all inputs ...
        io_oeb[23:16] = 8'h00;             // ... except the outputs
    end
    assign irq = {2'b00, done_sticky};
endmodule
