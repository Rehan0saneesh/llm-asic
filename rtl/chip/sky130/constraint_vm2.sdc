# The first routed layout (c7f637c / 70ec804): mos_chip VM_SRAM = 1, 2-clock step, 10 MHz. Kept for reference.
# MoS-NanoH on SKY130 (Caravel user project). Clock = Caravel wb_clk_i, 10 MHz.
# VMEM is in SRAM macros (mos_chip VM_SRAM = 1): the sequencer and units run on gclk, the output of the
# clock-gating cell in mos_chip, which passes every second wb_clk_i edge. One unit step = cycles A + B. So:
#   gclk -> gclk paths              : 2 periods (the SSM state-update chain needs ~71 ns)
#   gclk -> SRAM read port (addr1)  : 1 period  (latched at the rising edge ending cycle A)
#   SRAM dout1 -> gclk / write port : HALF a period. OpenRAM drives dout after the falling edge in cycle B, and the
#                                     units / write port capture at the rising edge ending B. This is the binding
#                                     constraint: ~34.5 ns after placement (vec LUT path), so 20 MHz fails.
#   gclk -> SRAM write port (port 0): 2 periods (latched at the end of cycle B; csb0 is held off in cycle A by ph)
create_clock -name clk -period 100.0 [get_ports wb_clk_i]
create_generated_clock -name gclk -source [get_ports wb_clk_i] -edges {1 2 5} \
    [get_pins -hierarchical *u_icg.u_cg/GCLK]
# (pins collected by name: OpenSTA's -hierarchical patterns miss some pins of these escaped instance names)
set ram_wr {}
foreach p [get_pins -of_objects [get_cells -hierarchical *u_ram]] {
    if {[regexp {/(din0|addr0|wmask0|csb0)(\[|$)} [get_full_name $p]]} { lappend ram_wr $p }
}
set_multicycle_path -setup 2 -from [get_clocks gclk] -to $ram_wr
set_multicycle_path -hold 1  -from [get_clocks gclk] -to $ram_wr
set_input_delay  8.0 -clock clk [delete_from_list [all_inputs] [get_ports wb_clk_i]]
set_output_delay 8.0 -clock clk [all_outputs]
set_load 0.05 [all_outputs]
