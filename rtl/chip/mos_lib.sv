// MoS chip: small arithmetic helpers shared by all units (Yosys + Verilator friendly SV subset).
// Semantics match mos/chip/isa.py: rshr(v,s) = (v + 2^(s-1)) >>> s (s=0: v); sat = clamp to signed OW bits.

module mos_rshr #(parameter int W = 64, parameter int SW = 7) (
    input  logic signed [W-1:0]  v,
    input  logic        [SW-1:0] s,
    output logic signed [W-1:0]  y
);
    logic signed [W:0] vv, one;
    always_comb begin
        one = 1;
        vv  = {v[W-1], v};
        if (s == 0) y = v;
        else if (32'(s) >= W) y = '0;          // |v| < 2^(W-1) <= 2^(s-1): rounds to exactly 0 (and 2^(s-1)
                                                // would not fit in W+1 bits)
        else begin
            vv = vv + (one <<< (s - 1));
            vv = vv >>> s;
            y  = vv[W-1:0];
        end
    end
endmodule

module mos_sat #(parameter int IW = 64, parameter int OW = 16) (
    input  logic signed [IW-1:0] v,
    output logic signed [OW-1:0] y
);
    localparam logic signed [IW-1:0] MX = (IW'(1) <<< (OW - 1)) - 1;
    localparam logic signed [IW-1:0] MN = -(IW'(1) <<< (OW - 1));
    always_comb begin
        if (v > MX)      y = MX[OW-1:0];
        else if (v < MN) y = MN[OW-1:0];
        else             y = v[OW-1:0];
    end
endmodule

// number of significant bits of an unsigned value (0 -> 0)
module mos_bitlen #(parameter int W = 48, parameter int OW = 7) (
    input  logic [W-1:0]  v,
    output logic [OW-1:0] n
);
    always_comb begin
        n = '0;
        for (int i = 0; i < W; i++)
            if (v[i]) n = OW'(i + 1);
    end
endmodule

// Glitch-free clock gate: gclk follows clk while en (en is latched while clk is low).
// MOS_SKY130 (set by sky130/synth.sh) maps it to the sky130_fd_sc_hd integrated clock-gating cell.
module mos_icg (
    input  logic clk,
    input  logic en,
    output logic gclk
);
`ifdef MOS_SKY130
    sky130_fd_sc_hd__dlclkp_4 u_cg (.CLK(clk), .GATE(en), .GCLK(gclk));
`else
    logic en_l;
    always_latch if (!clk) en_l = en;
    assign gclk = clk & en_l;
`endif
endmodule
