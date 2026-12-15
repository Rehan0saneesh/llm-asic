read_db /home/rehan/eda/orfs-2024/flow/results/sky130hd/mos_nanoh/qb8_d040_pad3/6_final.odb
set b [ord::get_db_block]
set dbu [$b getDbUnitsPerMicron]
set fc [open /home/rehan/llm-asic/llm-asic/docs/fig/floorplan_cells.csv w]
set fm [open /home/rehan/llm-asic/llm-asic/docs/fig/floorplan_macros.txt w]
foreach i [$b getInsts] {
  set m [$i getMaster]
  set bb [$i getBBox]
  set x0 [expr {[$bb xMin]/double($dbu)}]; set y0 [expr {[$bb yMin]/double($dbu)}]
  set x1 [expr {[$bb xMax]/double($dbu)}]; set y1 [expr {[$bb yMax]/double($dbu)}]
  if {[$m isBlock]} { puts $fm "[$i getName] $x0 $y0 $x1 $y1" } elseif {![string match *tapvpwr* [$m getName]] && ![string match *fill* [$m getName]] && ![string match *decap* [$m getName]]} {
    puts $fc "[expr {($x0+$x1)/2}],[expr {($y0+$y1)/2}],[expr {($x1-$x0)*($y1-$y0)}]"
  }
}
close $fc; close $fm
set die [$b getDieArea]
puts "DIE [expr {[$die xMax]/double($dbu)}] [expr {[$die yMax]/double($dbu)}]"
