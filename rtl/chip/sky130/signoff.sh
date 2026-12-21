#!/bin/bash
# Sign-off checks of a finished layout: VDD/VSS metal short, magic DRC (drc(full)), LVS (magic extract + netgen).
# The OpenRAM macros are LEF abstracts in DRC and LVS (their bit-cell arrays use foundry rule exceptions).
#   FLOW_VARIANT=ps40 [OUT=~/eda/runs/signoff_ps40] ./signoff.sh        (~2 h; peak ~17 GB in the extraction)
# Needs magic >= 8.3.693 (MAGIC), netgen + python with klayout (SIGNOFF_BIN), OpenROAD (OPENROAD_EXE), the PDK (PDK_ROOT).
# Exit 0 only if all three pass. Not covered: antennas, density, SRAM internals, ChipFoundry precheck.
HERE=$(cd "$(dirname "$0")" && pwd); V=${FLOW_VARIANT:?set FLOW_VARIANT}
export PDK_ROOT=${PDK_ROOT:-$HOME/eda/pdk} PDK=sky130A
FLOW_HOME=${FLOW_HOME:-$HOME/eda/orfs-2024/flow}; R=$FLOW_HOME/results/sky130hd/mos_nanoh/$V
OPENROAD_EXE=${OPENROAD_EXE:-$HOME/eda/mamba/envs/openroad/bin/openroad}
SIGNOFF_BIN=${SIGNOFF_BIN:-$HOME/eda/mamba/envs/signoff/bin}; MAGIC=${MAGIC:-$HOME/eda/magic-new/bin/magic}
T=$PDK_ROOT/$PDK/libs.tech; L=$PDK_ROOT/$PDK/libs.ref; TOP=mos_caravel_core
OUT=${OUT:-$HOME/eda/runs/signoff_$V}; mkdir -p "$OUT"; cd "$OUT" || exit 1
mag() { "$MAGIC" -dnull -noconsole -rcfile $T/magic/$PDK.magicrc "$1" < /dev/null; }
READ="lef read $L/sky130_sram_macros/lef/sky130_sram_2kbyte_1rw1r_32x512_8.lef
gds noduplicates true
gds read $R/6_final.gds
load $TOP
select top cell"
fail=0
echo "=== short check $(date +%T)"
"$SIGNOFF_BIN/python" "$HERE/check_pg_short.py" $R/6_final.gds $R/6_final.def || fail=1

echo "=== LVS $(date +%T)"
cat > pwr.tcl <<E1
read_db $R/6_final.odb
set rm {}
foreach l [[ord::get_db] getLibs] { foreach m [\$l getMasters] { set n [\$m getName]
  if {[string match *__fill_* \$n] || [string match *__tap* \$n]} { lappend rm \$n } } }
write_verilog -include_pwr_gnd -remove_cells \$rm pwr.v
exit
E1
printf '%s\n' "$READ" "extract no all" "extract do local" "extract unique notopports" "extract all" "ext2spice lvs" \
  "ext2spice -o layout.spice" "quit -noprompt" > ext.tcl
cat > lvs.tcl <<E2
set c1 [readnet spice layout.spice]
set c2 [readnet spice $L/sky130_fd_sc_hd/spice/sky130_fd_sc_hd.spice]
readnet verilog pwr_uc.v \$c2
lvs "\$c1 $TOP" "\$c2 $TOP" $T/netgen/${PDK}_setup.tcl lvs.rpt -blackbox
E2
rm -f layout.spice lvs.log pwr.v pwr_uc.v
$OPENROAD_EXE -exit pwr.tcl > pwr.log 2>&1; python3 "$HERE/lvs_uncase.py" pwr.v pwr_uc.v > uncase.log
mag ext.tcl > ext.log 2>&1; rm -f ./*.ext
"$SIGNOFF_BIN/netgen" -batch source lvs.tcl > lvs.log 2>&1 < /dev/null
sed -n '/^Circuit 1 contains.*nets,.*Circuit 2/h;/^Final result/,$p' lvs.log | grep -v "^$"
grep -q "^Circuits match uniquely" lvs.log || fail=1

echo "=== DRC $(date +%T)"
{ echo "$READ"; cat <<'E3'
drc euclidean on
drc style drc(full)
drc check
drc catchup
set fh [open drc.rpt w]; set bx [open drc_boxes.tsv w]; set n 0; set s [cif scale out]
foreach {why boxes} [drc listall why] {
  puts $fh "[llength $boxes]\t$why"; incr n [llength $boxes]
  foreach b $boxes { puts $bx "$why\t[expr {[lindex $b 0]*$s}]\t[expr {[lindex $b 1]*$s}]\t[expr {[lindex $b 2]*$s}]\t[expr {[lindex $b 3]*$s}]" }
}
puts $fh "TOTAL $n"; close $fh; close $bx
quit -noprompt
E3
} > drc.tcl
rm -f drc.rpt; mag drc.tcl > drc.log 2>&1
cat drc.rpt; grep -qx "TOTAL 0" drc.rpt || fail=1
echo "=== SIGNOFF $V $([ $fail = 0 ] && echo PASS || echo FAIL) $(date)"
exit $fail
