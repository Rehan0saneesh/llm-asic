#!/bin/bash
# Fast SKY130 synthesis of the MoS chip (Yosys + ABC per module, then flatten), producing the netlist that the
# OpenROAD-flow-scripts floorplan/place/CTS/route steps consume (ORFS-2024's own hierarchical synth cannot parse
# this Yosys version's `stat` output, and flat ABC over the whole chip takes hours).
#   [SYNTH_OUT=dir] [PIPE=1] ./synth.sh [GEN_DIR]     (PIPE: mos_caravel_core parameter, extra pipeline registers)
#       -> out/1_synth.v, out/synth_stat.txt
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
CHIP=$(dirname "$HERE")
GEN=${1:-$CHIP/../../build/nano/rtl/gen}
GEN=$(cd "$GEN" && pwd)
PLAT=$HOME/eda/orfs-2024/flow/platforms/sky130hd
LIB=$PLAT/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
OUT=${SYNTH_OUT:-$HERE/out}; mkdir -p "$OUT"
SRAM=${SRAM_ROOT:-$HOME/eda/sram}/sky130_sram_macros/sky130_sram_2kbyte_1rw1r_32x512_8     # ./get_sram.sh
SRAM_LIB=$SRAM/sky130_sram_2kbyte_1rw1r_32x512_8_TT_1p8V_25C.lib
DONT="-dont_use *probe* -dont_use *lpflow* -dont_use *clkdly* -dont_use *dlygate* -dont_use *dlymetal*"
cat > "$OUT/synth.ys" <<EOF
read_liberty -lib $LIB
read_liberty -lib $SRAM_LIB
read_verilog -sv -DMOS_SKY130 -I$GEN $CHIP/mos_lib.sv $CHIP/mos_matvec.sv $CHIP/mos_vec.sv $CHIP/mos_conv.sv $CHIP/mos_ssm.sv \
  $CHIP/mos_attn.sv $CHIP/mos_router.sv $CHIP/mos_chip.sv $GEN/mos_chip_rom.sv $CHIP/caravel/mos_caravel_core.sv \
  $HERE/mos_vmem_sram.sv
hierarchy -check -top mos_caravel_core -chparam PIPE ${PIPE:-0}
synth -top mos_caravel_core
opt -purge
dfflibmap -liberty $LIB $DONT
abc -liberty $LIB -D 50000 $DONT
flatten
opt_clean -purge
setundef -zero
splitnets
hilomap -singleton -hicell sky130_fd_sc_hd__conb_1 HI -locell sky130_fd_sc_hd__conb_1 LO
insbuf -buf sky130_fd_sc_hd__buf_4 A X
opt_clean -purge
tee -o $OUT/synth_stat.txt stat -liberty $LIB
write_verilog -noattr -noexpr -nohex -nodec $OUT/1_synth.v
EOF
yosys -q -l "$OUT/synth.log" -s "$OUT/synth.ys"
grep "Chip area" "$OUT/synth_stat.txt"
