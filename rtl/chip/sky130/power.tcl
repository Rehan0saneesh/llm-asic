# Power estimate of a finished layout with explicit, uniform switching activity (OpenSTA's default activity gives
# meaningless numbers on this design: ~0 for the old 2-cycle build, ~0.5 W for the 3-cycle one, because the
# propagated activity either dies at the gated clock or explodes through the XOR-heavy ROM logic).
#   ODB=<6_final.odb> SDC=<6_final.sdc> [SPEF=<6_final.spef>] openroad -no_init -exit power.tcl
# Prints "POWER <activity> <total W> <internal> <switching> <leakage>" per activity
# (transitions per clock cycle on every net, duty 0.5).
set P $::env(FLOW_HOME)/platforms/sky130hd
set S $::env(HOME)/eda/sram/sky130_sram_macros/sky130_sram_2kbyte_1rw1r_32x512_8
read_lef $P/lef/sky130_fd_sc_hd.tlef
read_lef $P/lef/sky130_fd_sc_hd_merged.lef
read_lef $S/sky130_sram_2kbyte_1rw1r_32x512_8.lef
read_liberty $P/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
read_liberty $S/sky130_sram_2kbyte_1rw1r_32x512_8_TT_1p8V_25C.lib
read_db $::env(ODB)
read_sdc $::env(SDC)
if {[info exists ::env(SPEF)] && [file exists $::env(SPEF)]} { read_spef $::env(SPEF) } else {
    source $P/setRC.tcl; estimate_parasitics -placement }
foreach a {0.05 0.1 0.2} {
    set_power_activity -global -activity $a -duty 0.5
    set r [sta::design_power [sta::cmd_corner]]
    puts "POWER $a [lindex $r 3] [lindex $r 0] [lindex $r 1] [lindex $r 2]"
}
