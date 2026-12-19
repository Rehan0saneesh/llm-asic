# MoS-NanoH on SKY130 (Caravel user project). Clock = Caravel wb_clk_i.
# VMEM is in SRAM macros with registered read data (mos_chip VM_SRAM = 2). The sequencer and units run on gclk, the
# output of the clock-gating cell in mos_chip, which passes every third wb_clk_i edge. One unit step = cycles
# A + B + C:
#   gclk -> gclk paths              : 3 periods (the SSM state-update chain, ~71 ns)
#   gclk -> SRAM read port (addr1)  : 1 period  (latched at the rising edge ending A)
#   SRAM dout1 -> read register     : half a period (OpenRAM drives dout after the falling edge in B; the register
#                                     loads at the rising edge ending B). Only the macro select + byte mux.
#   read register -> gclk / write port : 1 period (C). This was half a period in the 2-cycle build (VM_SRAM = 1),
#                                     whose vec-LUT path (~34.5 ns) set the clock at 10 MHz.
#   gclk -> SRAM write port (port 0): 3 periods (latched at the end of C; csb0 is held off in A and B)
# The clock period is overridable (CLK_PERIOD_NS) for sweeps; the default is the target of this build.
if {[info exists ::env(CLK_PERIOD_NS)]} { set per $::env(CLK_PERIOD_NS) } else { set per 40.0 }
create_clock -name clk -period $per [get_ports wb_clk_i]
create_generated_clock -name gclk -source [get_ports wb_clk_i] -edges {1 2 7} \
    [get_pins -hierarchical *u_icg.u_cg/GCLK]
# (pins collected by name: OpenSTA's -hierarchical patterns miss some pins of these escaped instance names)
set ram_wr {}
foreach p [get_pins -of_objects [get_cells -hierarchical *u_ram]] {
    if {[regexp {/(din0|addr0|wmask0|csb0)(\[|$)} [get_full_name $p]]} { lappend ram_wr $p }
}
set_multicycle_path -setup 3 -from [get_clocks gclk] -to $ram_wr
set_multicycle_path -hold 2  -from [get_clocks gclk] -to $ram_wr
set_input_delay  [expr {0.2 * $per}] -clock clk [delete_from_list [all_inputs] [get_ports wb_clk_i]]
set_output_delay [expr {0.2 * $per}] -clock clk [all_outputs]
set_load 0.05 [all_outputs]
