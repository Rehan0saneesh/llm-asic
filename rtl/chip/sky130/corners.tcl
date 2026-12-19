# Multi-corner STA of a finished layout: setup / hold worst slack and TNS with the standard-cell library of each
# corner and the extracted parasitics. The OpenRAM macro has a TT liberty only, so it is TT in every corner
# (its own timing is an analytical estimate anyway, see docs.pdf §9).
#   ODB=6_final.odb SDC=6_final.sdc SPEF=6_final.spef [CORNERS="ss_100C_1v60 tt_025C_1v80 ff_n40C_1v95"] \
#   openroad -no_init -exit corners.tcl
# Libraries from $PDK_ROOT/sky130A (ciel). Prints "CORNER <name> setup_ws <ns> hold_ws <ns>", then the worst paths.
# NWORST=n adds the n worst setup paths of the first corner (rtl/chip/sky130/path_nets.py names their logic).
set PDK [expr {[info exists ::env(PDK_ROOT)] ? $::env(PDK_ROOT) : "$::env(HOME)/eda/pdk"}]/sky130A/libs.ref
set S $PDK/sky130_sram_macros
set P $::env(FLOW_HOME)/platforms/sky130hd
set corners [expr {[info exists ::env(CORNERS)] ? $::env(CORNERS) : "ss_100C_1v60 tt_025C_1v80 ff_n40C_1v95"}]
read_lef $P/lef/sky130_fd_sc_hd.tlef
read_lef $P/lef/sky130_fd_sc_hd_merged.lef
read_lef $S/lef/sky130_sram_2kbyte_1rw1r_32x512_8.lef
define_corners {*}$corners
foreach c $corners {
    read_liberty -corner $c $PDK/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__$c.lib
    read_liberty -corner $c $S/lib/sky130_sram_2kbyte_1rw1r_32x512_8_TT_1p8V_25C.lib
}
read_db $::env(ODB)
read_sdc $::env(SDC)
set_propagated_clock [all_clocks]
foreach c $corners { read_spef -corner $c $::env(SPEF) }
proc ws {c md} {        ;# worst slack of one corner, from the end-point report
    set f [file join [expr {[info exists ::env(TMPDIR)] ? $::env(TMPDIR) : "/tmp"}] corners_[pid].rpt]
    report_checks -corner $c -path_delay $md -format end -group_count 1 -endpoint_count 1 > $f
    set fh [open $f]; set r [read $fh]; close $fh; file delete $f
    set best ""
    foreach {m v} [regexp -all -inline {(-?[\d.]+) \((?:MET|VIOLATED)\)} $r] {
        if {$best eq "" || $v < $best} { set best $v }
    }
    return $best
}
foreach c $corners {
    puts "CORNER $c setup_ws [ws $c max] hold_ws [ws $c min]"
}
foreach c $corners {
    puts "=== worst setup path, $c"
    report_checks -corner $c -path_delay max -group_count 1
}
# NWORST=n: the n worst setup paths of the first corner, one per endpoint (map them to RTL nets with path_nets.py)
if {[info exists ::env(NWORST)]} {
    puts "=== $::env(NWORST) worst setup endpoints, [lindex $corners 0]"
    report_checks -corner [lindex $corners 0] -path_delay max -group_count $::env(NWORST) -endpoint_count 1
}
