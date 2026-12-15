#!/bin/bash
# Full P&R from the committed netlist out/1_synth.v: floorplan .. GDS (= full.sh minus synth). The re-spread (respread.tcl) runs after 3_4 by default (RESPREAD= disables)
# the respread.sh step after 3_4. Resume: SKIP_PREP=1 STEPS="<step> ..." ./run_pnr_full.sh. NETLIST=<file> overrides out/1_synth.v.
set -e
source ~/eda/orfs-env.sh
REPO=$(cd "$(dirname "$0")" && pwd)
CFG=$REPO/config.mk
V=${FLOW_VARIANT:-base}                    # FLOW_VARIANT=<name>: separate ORFS results/logs/reports (parallel runs)
export FLOW_VARIANT=$V
# tapeout defaults (same as config.mk), exported so respread.tcl sees them; RESPREAD= (empty) disables the re-spread
export CELL_PAD_IN_SITES_GLOBAL_PLACEMENT=${CELL_PAD_IN_SITES_GLOBAL_PLACEMENT:-3}
export CELL_PAD_IN_SITES_DETAIL_PLACEMENT=${CELL_PAD_IN_SITES_DETAIL_PLACEMENT:-3}
export RESPREAD_DENSITY=${RESPREAD_DENSITY:-${PLACE_DENSITY:-0.40}}
RESPREAD=${RESPREAD-1}
R=$FLOW_HOME/results/sky130hd/mos_nanoh/$V
run() { for s in "$@"; do echo "=== $s $(date +%T)"; (cd $FLOW_HOME && make $ORFS_MAKE_ARGS DESIGN_CONFIG=$CFG FLOW_VARIANT=$V do-$s); done; }
if [ -z "$SKIP_PREP" ]; then
  rm -rf $R $FLOW_HOME/{logs,reports,objects}/sky130hd/mos_nanoh/$V
  for d in logs reports objects results; do mkdir -p $FLOW_HOME/$d/sky130hd/mos_nanoh/$V; done
  cp ${NETLIST:-$REPO/out/1_synth.v} $R/1_synth.v; cp $REPO/constraint.sdc $R/1_synth.sdc
  run 2_1_floorplan 2_2_floorplan_io 2_3_floorplan_tdms 2_4_floorplan_macro 2_5_floorplan_tapcell 2_6_floorplan_pdn 2_floorplan \
      3_1_place_gp_skip_io 3_2_place_iop 3_3_place_gp 3_4_place_resized
  if [ -n "$RESPREAD" ]; then                       # needed after 3_4 (DPL-0036 / DP stall); RESPREAD_DENSITY default 0.40
    cp $R/3_4_place_resized.odb $R/3_4_place_resized.pre_respread.odb
    echo "=== respread $(date +%T)"
    (cd $FLOW_HOME && $OPENROAD_EXE -no_init -exit $REPO/respread.tcl)
  fi
fi
run ${STEPS:-3_5_place_dp 3_place 3_place.sdc 4_1_cts 4_cts 5_1_grt 5_2_fillcell 5_3_route 5_route 5_route.sdc 6_1_fill 6_1_fill.sdc 6_final.sdc 6_report gds}
# post-route antenna check on the final layout (ORFS only checks the global routes) -> reports/.../6_antenna_dr.rpt
if [[ " ${STEPS:-gds} " == *" gds "* ]]; then
  echo "=== antenna_dr $(date +%T)"
  (cd $FLOW_HOME && make -f Makefile -f $REPO/eco.mk DESIGN_CONFIG=$CFG FLOW_VARIANT=$V ECO_TCL=$REPO/antenna_dr.tcl do-tcl)
fi
echo "=== DONE $(date +%T)"
