#!/bin/bash
# Build and start the bridge + chip co-simulation; prints the serial port path.
#   [OBJ=build_dir] firmware/rp2040/cosim/run_cosim.sh [GEN_DIR]   (default build/nano/rtl/gen, build/cosim_rp2040)
set -e
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$HERE/../../.." && pwd); CHIP=$ROOT/rtl/chip
GEN=$(cd "${1:-$ROOT/build/nano/rtl/gen}" && pwd); OBJ=${OBJ:-$ROOT/build/cosim_rp2040}
if [ ! -x $OBJ/Vcosim ]; then
verilator --cc --exe --build -j 8 -O2 --x-assign 0 --x-initial 0 -Wno-WIDTH -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM \
  -Wno-CASEINCOMPLETE -Wno-SYNCASYNCNET -Wno-ALWCOMBORDER -Wno-UNOPTFLAT -Wno-MULTIDRIVEN -Wno-LATCH \
  --top-module mos_caravel_core -I"$GEN" --Mdir $OBJ -o Vcosim \
  -CFLAGS "-O2 -I$HERE/shim" \
  $CHIP/mos_lib.sv $CHIP/mos_matvec.sv $CHIP/mos_vec.sv $CHIP/mos_conv.sv $CHIP/mos_ssm.sv $CHIP/mos_attn.sv \
  $CHIP/mos_router.sv $CHIP/mos_chip.sv $CHIP/sky130/sim/sky130_sram_2kbyte_1rw1r_32x512_8.sv \
  $CHIP/sky130/mos_vmem_sram.sv "$GEN/mos_chip_rom.sv" $CHIP/caravel/mos_caravel_core.sv \
  $HERE/harness.cpp $HERE/bridge_unit.c -LDFLAGS -lutil > $OBJ.log 2>&1 || { tail -30 $OBJ.log; exit 1; }
fi
exec $OBJ/Vcosim
