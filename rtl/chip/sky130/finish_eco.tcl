# In-place finishing ECO on a routed database (nothing is re-routed):
#   HOLD_SWAP="inst ..."  delay cells to replace by clkdlybuf4s50_1 (same 3.68 um footprint as the 4s15/18/25 cells). The
#                         existing contacts must lie inside its pins: check first, LVS and DRC confirm.
#   top-level VDD / VSS pins on every met4 and met5 strap (the flow leaves the supplies without pins)
#   ANT_IN=<results odb, no .odb> ANT_OUT=<...>   via eco.mk (ECO_TCL=finish_eco.tcl do-tcl)
source $::env(SCRIPTS_DIR)/load.tcl
set R $::env(RESULTS_DIR)
load_design $::env(ANT_IN).odb 6_final.sdc
set_propagated_clock [all_clocks]
set block [ord::get_db_block]
set m [[ord::get_db] findMaster sky130_fd_sc_hd__clkdlybuf4s50_1]
foreach n [expr {[info exists ::env(HOLD_SWAP)] ? $::env(HOLD_SWAP) : ""}] {
  set i [$block findInst $n]
  set old [[$i getMaster] getName]
  if {![string match "*__clkdlybuf4s*_1" $old] || ![$i swapMaster $m]} { error "cannot swap $n ($old)" }
  puts "FIN $n: $old -> clkdlybuf4s50_1"
}
foreach {n type} {VDD POWER VSS GROUND} {
  set net [$block findNet $n]
  if {[llength [$net getBTerms]]} continue
  set bt [odb::dbBTerm_create $net $n]
  $bt setIoType INOUT
  $bt setSigType $type
  set k 0
  foreach sw [$net getSWires] {
    foreach s [$sw getWires] {
      if {[$s isVia]} continue
      set l [$s getTechLayer]
      if {[$l getName] ni {met4 met5}} continue
      set bp [odb::dbBPin_create $bt]
      odb::dbBox_create $bp $l [$s xMin] [$s yMin] [$s xMax] [$s yMax]
      $bp setPlacementStatus FIRM
      incr k
    }
  }
  puts "FIN pin $n: $k straps"
}
check_placement -verbose
write_db $R/$::env(ANT_OUT).odb
check_antennas -report_file $::env(REPORTS_DIR)/$::env(ANT_OUT)_antenna.log -report_violating_nets
extract_parasitics -ext_model_file $::env(RCX_RULES)
write_spef $R/$::env(ANT_OUT).spef
puts "FIN DONE"
