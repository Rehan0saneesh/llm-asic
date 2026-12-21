# Post-route ECO for max-slew / max-cap / antenna violations found by the final (RCX-extracted) report.
# The flow's pre-route repair_design works from global-route estimates, which on the long ROM bank-select and
# address nets came out 2.5-3x below the extracted wire capacitance (coupling in the dense ROM banks), so ~80
# drivers ended up over the 1.5 ns slew limit; detours in detailed routing also created 8 new antenna violations.
#
# ECO_PHASE=place : <ECO_IN>.odb + .spef (default 6_final) -> repair_design on the RCX slew/cap violators only
#                   (other nets dont_touch, wire cap x ECO_WIRE_CAP_SCALE), + one diode per pin in ECO_ANT (a
#                   post-route check_antennas report), [ECO_HOLD_MARGIN: hold repair], re-legalize, fillers
#                   -> 7_1_eco_place.odb
# ECO_PHASE=route : 7_1_eco_place.odb -> fresh global route + full detailed route (~90 min, ~18 GB) ->
#                   7_2_eco_route.odb/.spef, post-route antenna report 7_eco_antenna.log, RCX slew/cap/timing checks
# Rounds: copy 7_2_eco_route.* / 7_eco_antenna.log to round-named files, then place with ECO_IN=<that> ECO_ANT=<log>.
# NOTE: ORFS itself checks antennas only on global routes (5_1_grt antenna.log), never after detailed routing.
# Run inside the ORFS environment: cd $FLOW_HOME && make -f Makefile -f <sky130>/eco.mk ... ECO_TCL=<this> do-tcl
source $::env(SCRIPTS_DIR)/load.tcl
set R $::env(RESULTS_DIR)
set phase [expr {[info exists ::env(ECO_PHASE)] ? $::env(ECO_PHASE) : "place"}]
set_thread_count $::env(NUM_CORES)

# DONT_USE must be set here too: the flow scripts set it per step, and without it repair_design inserted probe_p_8 /
# probec_p_8 (buffers with met4/met5 probe pads on VPWR, VGND and X), which shorted onto the met4/met5 power straps.
set_dont_use $::env(DONT_USE_CELLS)

proc probe_insts {} {
  set l {}
  foreach i [[ord::get_db_block] getInsts] {
    if {[string match "*__probe*" [[$i getMaster] getName]]} { lappend l $i }
  }
  return $l
}

proc viol_summary {tag} {
  puts "ECO $tag: max slew [sta::max_slew_violation_count] / max cap [sta::max_capacitance_violation_count] /\
        max fanout [sta::max_fanout_violation_count] violations"
}

if {$phase == "place" && [info exists ::env(ECO_SWAP_PROBE)]} {
  # ECO_SWAP_PROBE=1: only replace probe cells by buf_8 (same function, pin names and 5.52 um footprint, in place)
  set IN [expr {[info exists ::env(ECO_IN)] ? $::env(ECO_IN) : "6_final"}]
  load_design $IN.odb 6_final.sdc
  set nm [[ord::get_db] findMaster sky130_fd_sc_hd__buf_8]
  foreach i [probe_insts] {
    puts "ECO swap [$i getName] [[$i getMaster] getName] -> buf_8"
    if {![$i swapMaster $nm]} { error "swapMaster failed on [$i getName]" }
  }
  check_placement -verbose
  write_db $R/7_1_eco_place.odb
} elseif {$phase == "place"} {
  # inputs: routed db + its RCX spef (+ optional post-route antenna report); round tag for new instance names
  set K [expr {[info exists ::env(ECO_WIRE_CAP_SCALE)] ? $::env(ECO_WIRE_CAP_SCALE) : 3.0}]
  set IN [expr {[info exists ::env(ECO_IN)] ? $::env(ECO_IN) : "6_final"}]
  set ANT [expr {[info exists ::env(ECO_ANT)] ? $::env(ECO_ANT) : ""}]
  set TAG [expr {[info exists ::env(ECO_TAG)] ? $::env(ECO_TAG) : "eco1"}]
  load_design $IN.odb 6_final.sdc
  set_propagated_clock [all_clocks]
  read_spef $R/$IN.spef
  viol_summary "before (RCX)"
  # target nets = nets of every pin over the max-slew / max-cap limit with extracted parasitics
  set rpt $::env(REPORTS_DIR)/7_${TAG}_targets.rpt
  report_check_types -max_slew -max_capacitance -violators > $rpt
  set targets {}
  set fh [open $rpt]
  while {[gets $fh l] >= 0} {
    if {[regexp {^(\S+/\S+)\s+[-\d.]+\s+[-\d.]+\s+[-\d.]+ \(VIOLATED\)} $l -> p]} {
      dict set targets [get_full_name [get_nets -of_objects [get_pins $p]]] 1
    }
  }
  close $fh
  puts "ECO target nets: [dict size $targets]"

  remove_fillers
  # repair only the target nets, with wire capacitance scaled up to match extraction (dense-ROM coupling)
  set_dont_touch [get_nets *]
  foreach n [dict keys $targets] { unset_dont_touch [get_nets $n] }
  set_wire_rc -signal -resistance 8.929e-04 -capacitance [expr 1.72375e-04 * $K]
  estimate_parasitics -placement
  repair_design -verbose
  unset_dont_touch [get_nets *]
  # ECO_HOLD_MARGIN (ns): hold repair at this (TT) corner with margin, to cover the FF corner (the flow's single-
  # corner hold repair leaves some clk -> gclk paths at ~0 ns in FF, where the clock trees' skew dominates)
  if {[info exists ::env(ECO_HOLD_MARGIN)]} {
    repair_timing -hold -hold_margin $::env(ECO_HOLD_MARGIN) -verbose
  }

  # one diode on every gate pin the post-route antenna check flagged (diode_2 lifts the side-area limit to ~2600)
  if {$ANT != ""} {
    set block [ord::get_db_block]
    set dm [[ord::get_db] findMaster sky130_fd_sc_hd__diode_2]
    set nd 0
    set fh [open $ANT]
    while {[gets $fh l] >= 0} {
      if {![regexp {^\s+Pin: (\S+)/(\S+) } $l -> iname pname]} continue
      set inst [sta::sta_to_db_inst [get_cells $iname]]
      set net [[$inst findITerm $pname] getNet]
      set d [odb::dbInst_create $block $dm "${TAG}_DIODE_$nd"]
      [$d findITerm DIODE] connect $net
      set loc [$inst getLocation]
      $d setLocation [lindex $loc 0] [lindex $loc 1]
      $d setPlacementStatus PLACED
      incr nd
    }
    close $fh
    puts "ECO inserted $nd diodes"
  }

  set_placement_padding -global -left $::env(CELL_PAD_IN_SITES_DETAIL_PLACEMENT) \
      -right $::env(CELL_PAD_IN_SITES_DETAIL_PLACEMENT)
  detailed_placement
  check_placement -verbose
  filler_placement $::env(FILL_CELLS)
  check_placement
  write_db $R/7_1_eco_place.odb
} elseif {$phase == "route"} {
  # NOTE: global_route in the place phase drops the existing detailed routing, so this is a full detailed route
  # of the patched placement (~75 min, ~18 GB), then the same RCX-based checks as the final report.
  load_design 7_1_eco_place.odb 6_final.sdc
  set_propagated_clock [all_clocks]
  if {[llength [probe_insts]] > 0} { error "probe cells in the netlist (met4/met5 pads short to the power straps)" }
  # drop all old signal wires: buffers inserted into routed nets leave split, non-orthogonal leftovers that
  # detailed_route refuses (DRT-1010); this phase re-routes everything anyway
  set nw 0
  foreach net [[ord::get_db_block] getNets] {
    if {[$net getSigType] in {POWER GROUND}} continue
    set w [$net getWire]
    if {$w ne "NULL"} { odb::dbWire_destroy $w; incr nw }
  }
  puts "ECO removed old wires of $nw nets"
  source $::env(FASTROUTE_TCL)
  global_route -congestion_iterations 30 -guide_file $R/7_eco_route.guide
  detailed_route -output_drc $::env(REPORTS_DIR)/7_eco_route_drc.rpt -output_maze $R/7_eco_maze.log \
      -bottom_routing_layer $::env(MIN_ROUTING_LAYER) -top_routing_layer $::env(MAX_ROUTING_LAYER) \
      -save_guide_updates -verbose 1 -drc_report_iter_step 5
  write_db $R/7_2_eco_route.odb
  check_antennas -report_file $::env(REPORTS_DIR)/7_eco_antenna.log -report_violating_nets
  extract_parasitics -ext_model_file $::env(RCX_RULES)
  write_spef $R/7_2_eco_route.spef
  read_spef $R/7_2_eco_route.spef
  viol_summary "after ECO route (RCX)"
  report_check_types -max_slew -max_capacitance -max_fanout -violators
  report_worst_slack -max
  report_worst_slack -min
}
