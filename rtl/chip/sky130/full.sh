#!/bin/bash
# synth.sh then pnr.sh (floorplan .. GDS) for the final RTL
set -e
cd "$(dirname "$0")"
./synth.sh
source ~/eda/orfs-env.sh
R=$FLOW_HOME/results/sky130hd/mos_nanoh/base
rm -rf $R $FLOW_HOME/logs/sky130hd/mos_nanoh $FLOW_HOME/reports/sky130hd/mos_nanoh $FLOW_HOME/objects/sky130hd/mos_nanoh
for d in logs reports objects results; do mkdir -p $FLOW_HOME/$d/sky130hd/mos_nanoh/base; done
cp out/1_synth.v $R/1_synth.v; cp constraint.sdc $R/1_synth.sdc
./pnr.sh
