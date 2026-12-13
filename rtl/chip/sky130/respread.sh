#!/bin/bash
# Re-spread after resizing, then continue P&R from detailed placement.
set -e
source ~/eda/orfs-env.sh
R=$FLOW_HOME/results/sky130hd/mos_nanoh/base
[ -f $R/3_4_place_resized.pre_respread.odb ] || cp $R/3_4_place_resized.odb $R/3_4_place_resized.pre_respread.odb
cp $R/3_4_place_resized.pre_respread.odb $R/3_4_place_resized.odb
echo "=== respread $(date +%T)"
cd $FLOW_HOME && $OPENROAD_EXE -no_init -exit $HOME/llm-asic/rtl/chip/sky130/respread.tcl
cd $HOME/llm-asic/rtl/chip/sky130
STEPS="3_5_place_dp 3_place 3_place.sdc 4_1_cts 4_cts 5_1_grt 5_2_fillcell 5_3_route 5_route 5_route.sdc 6_1_fill 6_1_fill.sdc 6_final.sdc 6_report gds" ./pnr.sh
