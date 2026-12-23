# Apply an ant_stub.py plan to a routed database: diodes and fillers into the place of removed fillers, met1/met2 stubs
# appended to the nets' existing wires. Nothing else changes. Then antenna check, RCX extraction, slew/cap/timing.
#   ANT_IN=<results odb, no .odb> ANT_OUT=<...> ANT_PLAN=<plan.tsv>   via eco.mk (ECO_TCL=ant_stub.tcl do-tcl)
source $::env(SCRIPTS_DIR)/load.tcl
set R $::env(RESULTS_DIR)
load_design $::env(ANT_IN).odb 6_final.sdc
set_propagated_clock [all_clocks]
set db [ord::get_db]; set block [ord::get_db_block]; set tech [$db getTech]
foreach v {L1M1_PR_MR M1M2_PR M2M3_PR} { set via($v) [$tech findVia $v] }
foreach l {met1 met2 met3} { set lay($l) [$tech findLayer $l] }
proc place {name master x y orient} {
  set i [odb::dbInst_create $::block [$::db findMaster $master] $name]
  if {$i eq "NULL"} { error "cannot create $name" }
  $i setOrient [dict get {N R0 S R180 FN MY FS MX} $orient]
  $i setLocation $x $y
  $i setPlacementStatus PLACED
  foreach {p n} {VPWR VDD VPB VDD VGND VSS VNB VSS} {
    set it [$i findITerm $p]
    if {$it ne "NULL"} { $it connect [$::block findNet $n] }
  }
  return $i
}
proc find_net {n} {
  set x [$::block findNet $n]
  if {$x eq "NULL"} { set x [$::block findNet [string map {\\ {}} $n]] }
  if {$x eq "NULL"} { error "no net $n" }
  return $x
}
set plan [split [string trim [read [open $::env(ANT_PLAN)]]] "\n"]
foreach l $plan { set f [split $l "\t"]; if {[lindex $f 0] eq "X"} { odb::dbInst_destroy [$block findInst [lindex $f 1]] } }
array set c {D 0 F 0 W 0 W2 0 W3 0 W4 0 X 0}
foreach l $plan {
  set f [split $l "\t"]; set k [lindex $f 0]; incr c($k)
  switch $k {
    D { lassign $f _ name x y net o
        [[place $name sky130_fd_sc_hd__diode_2 $x $y $o] findITerm DIODE] connect [find_net $net] }
    F { lassign $f _ name x y master o; place $name $master $x $y $o }
    W - W2 - W3 - W4 {
        lassign $f _ net pts
        set e [odb::dbWireEncoder]
        $e append [[find_net $net] getWire]
        set m [expr {$k eq "W" ? "met1" : "met2"}]
        set first [split [lindex [split $pts ";"] 0] ,]
        if {$k eq "W2"} {
          $e newPath $lay(met1) ROUTED; $e addPoint {*}$first; $e addTechVia $via(M1M2_PR)
        } elseif {$k eq "W4"} {
          $e newPath $lay(met3) ROUTED; $e addPoint {*}$first; $e addTechVia $via(M2M3_PR)
        } else { $e newPath $lay($m) ROUTED; $e addPoint {*}$first }
        foreach p [lrange [split $pts ";"] 1 end] { $e addPoint {*}[split $p ,] }
        if {$k ne "W"} { $e addTechVia $via(M1M2_PR) }
        $e addTechVia $via(L1M1_PR_MR)
        $e end
    }
  }
}
puts "ANTS applied: [array get c]"
check_placement -verbose
write_db $R/$::env(ANT_OUT).odb
write_def $R/$::env(ANT_OUT).def
check_antennas -report_file $::env(REPORTS_DIR)/$::env(ANT_OUT)_antenna.log -report_violating_nets
if {[info exists ::env(ANT_RCX)]} {
  extract_parasitics -ext_model_file $::env(RCX_RULES)
  write_spef $R/$::env(ANT_OUT).spef
  read_spef $R/$::env(ANT_OUT).spef
  report_check_types -max_slew -max_capacitance -violators > $::env(REPORTS_DIR)/$::env(ANT_OUT)_drv.rpt
  puts "ANTS after (RCX): max slew [sta::max_slew_violation_count] / max cap [sta::max_capacitance_violation_count]"
  report_worst_slack -max; report_worst_slack -min
}
puts "ANTS DONE"
