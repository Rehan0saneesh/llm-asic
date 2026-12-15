#!/bin/bash
# Fetch the OpenRAM SKY130 macro used for VMEM (sky130_sram_2kbyte_1rw1r_32x512_8: GDS, LEF, LIB, Verilog model)
# from efabless/sky130_sram_macros into $SRAM_ROOT (default ~/eda/sram). synth.sh and config.mk read it from there.
set -e
SRAM_ROOT=${SRAM_ROOT:-$HOME/eda/sram}
mkdir -p "$SRAM_ROOT" && cd "$SRAM_ROOT"
[ -d sky130_sram_macros ] || git clone -q --depth 1 --filter=blob:none --sparse https://github.com/efabless/sky130_sram_macros.git
cd sky130_sram_macros && git sparse-checkout set sky130_sram_2kbyte_1rw1r_32x512_8
ls -la sky130_sram_2kbyte_1rw1r_32x512_8/*.{gds,lef,lib}
