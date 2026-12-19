# Power of a finished layout from the switching activity of a gate-level simulation (instead of power.tcl's
# uniform activity). VCD from rtl/chip/sky130/gls/run_gls.sh with GLS_ARGS=+VCD (tb_caravel dumps the netlist nets).
#   ODB=6_final.odb SDC=6_final.sdc SPEF=6_final.spef VCD=tokens.vcd [SCOPE=tb_caravel/dut] \
#   openroad -no_init -exit power_vcd.tcl
# Prints "POWER_VCD <total W> <internal> <switching> <leakage>" and the power by group. Average over the VCD time
# (sequence reset + the simulated tokens, at the testbench clock: tb_caravel 10 ns = 100 MHz -> scale switching
# power by f / 100 MHz).
set P $::env(FLOW_HOME)/platforms/sky130hd
set S $::env(HOME)/eda/sram/sky130_sram_macros/sky130_sram_2kbyte_1rw1r_32x512_8
read_lef $P/lef/sky130_fd_sc_hd.tlef
read_lef $P/lef/sky130_fd_sc_hd_merged.lef
read_lef $S/sky130_sram_2kbyte_1rw1r_32x512_8.lef
read_liberty $P/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
read_liberty $S/sky130_sram_2kbyte_1rw1r_32x512_8_TT_1p8V_25C.lib
read_db $::env(ODB)
read_sdc $::env(SDC)
set_propagated_clock [all_clocks]
read_spef $::env(SPEF)
set scope [expr {[info exists ::env(SCOPE)] ? $::env(SCOPE) : "tb_caravel/dut"}]
read_power_activities -scope $scope -vcd $::env(VCD)

set r [sta::design_power [sta::cmd_corner]]
puts "POWER_VCD [lindex $r 3] [lindex $r 0] [lindex $r 1] [lindex $r 2]"
report_power
