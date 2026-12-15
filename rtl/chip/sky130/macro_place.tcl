# VMEM SRAM macros (sky130_sram_2kbyte_1rw1r_32x512_8, 683.1 x 416.54 um, pins on met4 at the top edge (port 1, reads)
# and bottom edge (port 0, writes)): one column on the left of the core, with ~111 um routing channels between
# macros. Origins are on the 0.46 x 2.72 um site grid. Sourced by ORFS 2_4_floorplan_macro (MACRO_PLACEMENT_TCL).
set block [ord::get_db_block]
set names {}
foreach inst [$block getInsts] {
  if {[[$inst getMaster] getName] == "sky130_sram_2kbyte_1rw1r_32x512_8"} { lappend names [$inst getName] }
}
set i 0
foreach n [lsort -dictionary $names] {
  set inst [$block findInst $n]
  set x 40.02
  set y [expr {40.8 + $i * 527.68}]
  $inst setOrient R0
  $inst setOrigin [ord::microns_to_dbu $x] [ord::microns_to_dbu $y]
  $inst setPlacementStatus FIRM
  puts "macro $n at ($x, $y)"
  incr i
}
