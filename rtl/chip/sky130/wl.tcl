# Per-net HPWL dump of a placed ODB: openroad -no_init -exit wl.tcl  (env ODB=<file> OUT=<csv>)
# CSV columns: name,fanout,hpwl_um,driver_master. Prints the total HPWL in metres.
read_db $::env(ODB)
set block [ord::get_db_block]
set dbu [$block getDbUnitsPerMicron]
set fh [open $::env(OUT) w]
puts $fh "name,fanout,hpwl_um,driver"
set tot 0.0
foreach net [$block getNets] {
  set st [$net getSigType]
  if {$st eq "POWER" || $st eq "GROUND"} continue
  set xs {}; set ys {}; set drv ""; set n 0
  foreach it [$net getITerms] {
    lassign [$it getAvgXY] ok x y
    if {!$ok} { set b [[$it getInst] getBBox]; set x [expr {([$b xMin]+[$b xMax])/2}]; set y [expr {([$b yMin]+[$b yMax])/2}] }
    lappend xs $x; lappend ys $y; incr n
    if {[$it isOutputSignal]} { set drv [[[$it getInst] getMaster] getName] }
  }
  foreach bt [$net getBTerms] {
    set bb [$bt getBBox]; lappend xs [$bb xCenter]; lappend ys [$bb yCenter]; incr n
  }
  if {$n < 2} continue
  set xs [lsort -integer $xs]; set ys [lsort -integer $ys]
  set h [expr {double([lindex $xs end]-[lindex $xs 0] + [lindex $ys end]-[lindex $ys 0])/$dbu}]
  set tot [expr {$tot + $h}]
  puts $fh "[$net getName],[expr {$n-1}],[format %.1f $h],$drv"
}
close $fh
puts [format "TOTAL_HPWL_m %.2f" [expr {$tot/1e6}]]
