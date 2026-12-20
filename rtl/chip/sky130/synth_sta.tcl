# Pre-layout STA of a synthesized netlist (no wires, ideal clocks): logic depth only, for comparing RTL variants
# (e.g. mos_chip PIPE = 0 / 1) before a layout. Routed numbers are much worse (the ROM nets are wire-dominated).
#   NETLIST=out/1_synth.v [CORNER=ss_100C_1v60] [CLK_PERIOD_NS=40] [NWORST=10] openroad -no_init -exit synth_sta.tcl
set PDK [expr {[info exists ::env(PDK_ROOT)] ? $::env(PDK_ROOT) : "$::env(HOME)/eda/pdk"}]/sky130A/libs.ref
set c [expr {[info exists ::env(CORNER)] ? $::env(CORNER) : "ss_100C_1v60"}]
set n [expr {[info exists ::env(NWORST)] ? $::env(NWORST) : 10}]
set P [expr {[info exists ::env(FLOW_HOME)] ? $::env(FLOW_HOME) : "$::env(HOME)/eda/orfs-2024/flow"}]/platforms/sky130hd
read_lef $P/lef/sky130_fd_sc_hd.tlef
read_lef $P/lef/sky130_fd_sc_hd_merged.lef
read_lef $PDK/sky130_sram_macros/lef/sky130_sram_2kbyte_1rw1r_32x512_8.lef
read_liberty $PDK/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__$c.lib
read_liberty $PDK/sky130_sram_macros/lib/sky130_sram_2kbyte_1rw1r_32x512_8_TT_1p8V_25C.lib
read_verilog $::env(NETLIST)
link_design mos_caravel_core
read_sdc [file dirname [info script]]/constraint.sdc
# REPAIR=1: buffer high-fanout / long-slew nets first (repair_design without placement: fanout and slew only),
# otherwise the unbuffered ROM select nets (thousands of loads) dominate every path.
if {[info exists ::env(REPAIR)] && $::env(REPAIR)} {
    set_dont_use [get_lib_cells {*/*probe* */*lpflow* */*clkdly* */*dlygate* */*dlymetal*}]
    set_max_fanout 16 [current_design]
    repair_design
}
# MODE=<opcode>: case analysis with the microcode opcode (u_chip.op, a combinational ROM output) held at that
# value, i.e. timing while one instruction runs. The unit muxes in mos_chip (VMEM / LUT ROM / CROM ports) select by
# op, so without it STA also times arcs between units that never run together (e.g. vec's vm_rdata-driven LUT
# address through the shared LUT ROM into the SSM's table registers). Paths launched by pc through op are not
# timed in this mode; run once without MODE for those.
if {[info exists ::env(MODE)]} {
    for {set b 0} {$b < 4} {incr b} {
        set drv [get_pins -of_objects [get_nets "u_chip.op\\\[$b\\\]"] -filter "direction == output"]
        set_case_analysis [expr {($::env(MODE) >> $b) & 1}] $drv
    }
    puts "MODE op = $::env(MODE)"
}
puts "CORNER $c"
report_worst_slack -max
report_worst_slack -min
report_tns
report_checks -path_delay max -group_count $n -endpoint_count 1 -format end
report_checks -path_delay max -fields {fanout} -digits 2
# full worst path of each clock group (rtl/chip/sky130/path_nets.py <log> <netlist> names their logic)
foreach g {clk gclk} { report_checks -path_delay max -path_group $g -fields {fanout} -digits 2 }
