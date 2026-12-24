# Power of a finished layout from the switching activity of a gate-level simulation (instead of power.tcl's
# uniform activity). VCD from rtl/chip/sky130/gls/run_gls.sh with GLS_ARGS=+VCD (tb_caravel dumps the netlist nets).
#   ODB=6_final.odb SDC=6_final.sdc SPEF=6_final.spef VCD=tokens.vcd [SCOPE=tb_caravel/dut] \
#   (or ACT=act.tsv from vcd_activity.py instead of VCD: the per-net way, which is the one that works) \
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
if {[info exists ::env(ACT)]} {
  # per-net activity from vcd_activity.py (transitions per testbench clock cycle = per design clock cycle; duty),
  # put on every driver pin of the net. OpenSTA's VCD reader matches only pins, and the GLS dumps nets.
  set fh [open $::env(ACT)]; set nset 0; set nmiss 0
  while {[gets $fh l] >= 0} {
    if {[string index $l 0] eq "#"} { puts "ACT $l"; continue }
    lassign [split $l "\t"] nm a d
    set n [sta::find_net [string trimleft $nm "\\"]]
    if {$n eq "NULL" || $n eq ""} { incr nmiss; continue }
    if {$a > 2.0} { set a 2.0 }
    foreach p [sta::net_driver_pins $n] {
      if {[sta::is_clock_src $p]} continue
      sta::set_power_pin_activity $p $a $d; incr nset
    }
  }
  close $fh
  puts "ACT annotated $nset driver pins, $nmiss nets not found"
} else {
  set scope [expr {[info exists ::env(SCOPE)] ? $::env(SCOPE) : "tb_caravel/dut"}]
  read_power_activities -scope $scope -vcd $::env(VCD)
}

set r [sta::design_power [sta::cmd_corner]]
puts "POWER_VCD [lindex $r 3] [lindex $r 0] [lindex $r 1] [lindex $r 2]"
report_power
