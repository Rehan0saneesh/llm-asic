# Antenna repair after detailed routing (what newer ORFS does in detail_route.tcl; this ORFS checks antennas only on
# the global routes, and diodes placed there do not survive detailed routing: ps40 had 12 nets after GRT repair,
# 414 after detailed routing). Loop: check_antennas on the routed wires -> repair_antennas (diodes / jumpers on the
# violating nets) -> incremental detailed_route, up to ANT_ITERS times.
#   ANT_IN=5_3_route [ANT_ITERS=5] [ANT_MARGIN=10]: cd $FLOW_HOME && make -f Makefile -f <sky130>/eco.mk \
#       DESIGN_CONFIG=<config.mk> FLOW_VARIANT=<v> ECO_TCL=<this> do-tcl      -> 7_ant_route.odb, 7_ant_route.rpt
# Then swap it in as 5_3_route.odb and regenerate 5_route .. GDS (run_pnr_full.sh SKIP_PREP=1 STEPS=...).
source $::env(SCRIPTS_DIR)/load.tcl
set R $::env(RESULTS_DIR)
set IN [expr {[info exists ::env(ANT_IN)] ? $::env(ANT_IN) : "5_3_route"}]
set N [expr {[info exists ::env(ANT_ITERS)] ? $::env(ANT_ITERS) : 5}]
set M [expr {[info exists ::env(ANT_MARGIN)] ? $::env(ANT_MARGIN) : 10}]
load_design $IN.odb 4_cts.sdc
set_propagated_clock [all_clocks]
set_thread_count $::env(NUM_CORES)
# repair_antennas works on global-route wires: load the guides that produced this routing (ANT_GUIDE, default the
# post-route ECO's 7_eco_route.guide, else ORFS's route.guide)
set G [expr {[info exists ::env(ANT_GUIDE)] ? $::env(ANT_GUIDE) : "7_eco_route.guide"}]
if {![file exists $R/$G]} { set G route.guide }
puts "ANT guides: $G"
read_guides $R/$G

set args {-save_guide_updates -verbose 1}
if {[info exists ::env(MIN_ROUTING_LAYER)]} { lappend args -bottom_routing_layer $::env(MIN_ROUTING_LAYER) }
if {[info exists ::env(MAX_ROUTING_LAYER)]} { lappend args -top_routing_layer $::env(MAX_ROUTING_LAYER) }
lappend args -output_drc $::env(REPORTS_DIR)/7_ant_route_drc.rpt

set nv [check_antennas]
puts "ANT before: $nv nets"
for {set k 1} {$k <= $N && $nv > 0} {incr k} {
    repair_antennas -iterations 1 -ratio_margin $M
    detailed_route {*}$args
    set nv [check_antennas]
    puts "ANT iteration $k: $nv nets"
}
check_antennas -report_file $::env(REPORTS_DIR)/7_ant_route.rpt -report_violating_nets
write_db $R/7_ant_route.odb
puts "ANT DONE: $nv nets left"
