#!/bin/bash
# Place & route the synthesized MoS chip netlist (out/1_synth.v from synth.sh) with OpenROAD-flow-scripts sky130hd,
# step by step (ORFS-2024's recursive make would otherwise re-run its own synthesis).
set -e
source ~/eda/orfs-env.sh
CFG=$(cd "$(dirname "$0")" && pwd)/config.mk
cd $FLOW_HOME
for s in ${STEPS:-2_1_floorplan 2_2_floorplan_io 2_3_floorplan_tdms 2_4_floorplan_macro 2_5_floorplan_tapcell 2_6_floorplan_pdn 2_floorplan \
         3_1_place_gp_skip_io 3_2_place_iop 3_3_place_gp 3_4_place_resized 3_5_place_dp 3_place 3_place.sdc \
         4_1_cts 4_cts 5_1_grt 5_2_fillcell 5_3_route 5_route 5_route.sdc \
         6_1_fill 6_1_fill.sdc 6_final.sdc 6_report gds}; do
    echo "=== $s $(date +%T)"
    make $ORFS_MAKE_ARGS DESIGN_CONFIG=$CFG do-$s
done
echo "=== DONE $(date +%T)"
