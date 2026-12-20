#!/bin/bash
# Caravel-core check: run sim_chip.py --sram first (it writes gen/ and the golden-checked out_tokens.txt), then
#   rtl/chip/caravel/run_tb_caravel.sh [BUILD_DIR]       (default: rtl/chip/build)
# TEMP=tq (multiple of 4) for a sampler image (sim_chip.py --sampler --temp tq). PIPE=1: mos_chip PIPE = 1.
set -e
HERE=$(cd "$(dirname "$0")" && pwd); CHIP=$(dirname "$HERE")
B=$(cd "${1:-$CHIP/build}" && pwd); N=$(wc -l < "$B/run/out_tokens.txt")
verilator --binary --timing -j 4 -O2 --x-assign 0 --x-initial 0 -Wno-WIDTH -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM \
  -Wno-CASEINCOMPLETE -Wno-SYNCASYNCNET -Wno-ALWCOMBORDER -Wno-UNOPTFLAT -Wno-MULTIDRIVEN -Wno-LATCH \
  --top-module tb_caravel +define+TB_PIPE=${PIPE:-0} -I"$B/gen" --Mdir "$B/obj_caravel" -o Vtbc \
  $CHIP/mos_lib.sv $CHIP/mos_matvec.sv $CHIP/mos_vec.sv $CHIP/mos_conv.sv $CHIP/mos_ssm.sv $CHIP/mos_attn.sv \
  $CHIP/mos_router.sv $CHIP/mos_chip.sv $CHIP/sky130/sim/sky130_sram_2kbyte_1rw1r_32x512_8.sv \
  $CHIP/sky130/mos_vmem_sram.sv "$B/gen/mos_chip_rom.sv" $HERE/mos_caravel_core.sv $HERE/tb_caravel.sv > /dev/null
cd "$B/run" && "$B/obj_caravel/Vtbc" +NTOK=$N +NGPIO=4 +TEMP=${TEMP:-0} | tail -1
if diff -q <(cut -d' ' -f1 out_tokens.txt) caravel_tokens.txt > /dev/null; then echo "CARAVEL CORE: $N/$N tokens match"
else echo "CARAVEL CORE: MISMATCH"; diff <(cut -d' ' -f1 out_tokens.txt) caravel_tokens.txt | head; exit 1; fi
