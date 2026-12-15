# Re-spread cells after 3_4 repair_design: the resizer's buffering/upsizing raised utilization 47%->67% overall and
# 130-160% locally in the central matvec/ROM region, which made 3_5 detailed placement fail (DPL-0036).
# Incremental Nesterov placement at a density above the post-resize utilization redistributes them.
# SRAM-VMEM build (PLACE_DENSITY 0.70): 3_4 grows area 32%->47% (31k buffers) and 3_5 ran >1 h without finishing;
# respread at 0.70 legalizes in seconds, HPWL 38.3 -> 48.8 m (flop build used 0.73).
set V [expr {[info exists ::env(FLOW_VARIANT)] ? $::env(FLOW_VARIANT) : "base"}]
set R $::env(HOME)/eda/orfs-2024/flow/results/sky130hd/mos_nanoh/$V
if {![info exists ::env(RESPREAD_DENSITY)]} { set ::env(RESPREAD_DENSITY) 0.40 }   ;# = PLACE_DENSITY (s98k)
read_db $R/3_4_place_resized.odb
# cell padding (sites): CELL_PAD_IN_SITES_GLOBAL_PLACEMENT if set (as in ORFS global_place.tcl), else 0
set pad [expr {[info exists ::env(CELL_PAD_IN_SITES_GLOBAL_PLACEMENT)] ? $::env(CELL_PAD_IN_SITES_GLOBAL_PLACEMENT) : 0}]
global_placement -incremental -density $::env(RESPREAD_DENSITY) -pad_left $pad -pad_right $pad
write_db $R/3_4_place_resized.odb
exit
