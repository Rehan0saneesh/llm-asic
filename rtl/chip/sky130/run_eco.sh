#!/bin/bash
# Post-route slew/cap repair of a finished layout (post_route_eco.tcl), ROUNDS rounds (default 2, buffers only: the
# post-route diodes of the first layout did not help, see docs.pdf §7.3), then swap the result in as 5_3_route.odb
# (original kept as 5_3_route.pre_eco.odb) and regenerate 5_route .. GDS + reports.
#   FLOW_VARIANT=vm3_40 [CLK_PERIOD_NS=40] [ROUNDS=2] [RESUME_ROUTE=1] ./run_eco.sh       (~95 min and ~18 GB per round)
set -e
source ~/eda/orfs-env.sh
HERE=$(cd "$(dirname "$0")" && pwd)
V=${FLOW_VARIANT:?set FLOW_VARIANT}
R=$FLOW_HOME/results/sky130hd/mos_nanoh/$V
export CELL_PAD_IN_SITES_DETAIL_PLACEMENT=${CELL_PAD_IN_SITES_DETAIL_PLACEMENT:-3}
eco() { (cd $FLOW_HOME && make -f Makefile -f $HERE/eco.mk DESIGN_CONFIG=$HERE/config.mk FLOW_VARIANT=$V \
         ECO_TCL=$HERE/post_route_eco.tcl do-tcl); }
IN=6_final
for k in $(seq 1 ${ROUNDS:-2}); do
  if [ -n "$RESUME_ROUTE" ] && [ $k = 1 ]; then echo "=== eco round 1: resume at route"; else   # RESUME_ROUTE=1: 7_1_eco_place.odb exists
  echo "=== eco round $k place (from $IN) $(date +%T)"
  ECO_PHASE=place ECO_IN=$IN ECO_TAG=eco$k eco
  fi
  echo "=== eco round $k route $(date +%T)"
  ECO_PHASE=route eco
  for e in odb spef; do cp $R/7_2_eco_route.$e $R/7_2_eco${k}_route.$e; done
  IN=7_2_eco${k}_route
done
echo "=== swap in $IN $(date +%T)"
[ -f $R/5_3_route.pre_eco.odb ] || cp $R/5_3_route.odb $R/5_3_route.pre_eco.odb
cp $R/$IN.odb $R/5_3_route.odb
SKIP_PREP=1 STEPS="5_route 5_route.sdc 6_1_fill 6_1_fill.sdc 6_final.sdc 6_report gds" $HERE/run_pnr_full.sh
echo "=== ECO DONE $(date +%T)"
