// Simulation-only (Verilator) model of the OpenRAM macro sky130_sram_2kbyte_1rw1r_32x512_8, with the same port
// timing as OpenRAM's own model (inputs registered on the rising edge, array read/written on the falling edge) but
// without its #delays, $displays, or the X it drives on dout at every rising edge. Like the silicon, dout holds its
// value until the next read. The array lives in a package so the testbench can read VMEM (mos_sram_sim::mem[ID]).
// Not for synthesis: the hardened design uses the macro's LEF/LIB/GDS.
package mos_sram_sim;
    logic [31:0] mem [16][512];
endpackage

module sky130_sram_2kbyte_1rw1r_32x512_8 #(parameter int ID = 0) (
    input  logic        clk0,
    input  logic        csb0,
    input  logic        web0,
    input  logic [3:0]  wmask0,
    input  logic [8:0]  addr0,
    input  logic [31:0] din0,
    output logic [31:0] dout0,
    input  logic        clk1,
    input  logic        csb1,
    input  logic [8:0]  addr1,
    output logic [31:0] dout1
);
    logic csb0_r, web0_r, csb1_r;
    logic [3:0] wmask0_r;
    logic [8:0] addr0_r, addr1_r;
    logic [31:0] din0_r;
    always_ff @(posedge clk0) begin csb0_r <= csb0; web0_r <= web0; wmask0_r <= wmask0; addr0_r <= addr0; din0_r <= din0; end
    always_ff @(posedge clk1) begin csb1_r <= csb1; addr1_r <= addr1; end
    always @(negedge clk0) begin
        if (!csb0_r && !web0_r)
            for (int b = 0; b < 4; b++)
                if (wmask0_r[b]) mos_sram_sim::mem[ID][addr0_r][8 * b +: 8] = din0_r[8 * b +: 8];
        if (!csb0_r && web0_r) dout0 <= mos_sram_sim::mem[ID][addr0_r];
    end
    always @(negedge clk1)
        if (!csb1_r) dout1 <= mos_sram_sim::mem[ID][addr1_r];
endmodule
