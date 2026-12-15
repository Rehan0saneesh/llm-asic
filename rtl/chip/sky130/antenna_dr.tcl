# Post-detailed-route antenna check. ORFS checks antennas only on global routes (5_1_grt antenna.log), which
# missed the violations created by detailed-route detours (8 GRT-stage nets vs 430 on the real wires).
# Used two ways: as POST_DETAIL_ROUTE_TCL (design already loaded, writes 5_3_antenna_dr.rpt) and standalone on
# 6_final.odb via eco.mk (run_pnr_full.sh after gds, writes 6_antenna_dr.rpt).
if {[ord::get_db_block] == "NULL"} {
  read_db $::env(RESULTS_DIR)/6_final.odb
  set rpt $::env(REPORTS_DIR)/6_antenna_dr.rpt
} else {
  set rpt $::env(REPORTS_DIR)/5_3_antenna_dr.rpt
}
check_antennas -report_file $rpt -report_violating_nets
