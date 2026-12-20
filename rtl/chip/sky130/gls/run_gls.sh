#!/bin/bash
# Gate-level simulation of the routed netlist (functional, zero-delay) with the official SKY130 cell models and the
# PDK's OpenRAM SRAM model, driven by caravel/tb_caravel.sv (Wishbone + GPIO). Compares the next tokens with a
# golden-checked RTL run (out_tokens.txt from sim_chip.py).
#   [GLS_ARGS=+VCD] rtl/chip/sky130/gls/run_gls.sh NETLIST RUN_DIR [NTOK=4] [NGPIO=1]   (+VCD: tokens.vcd for power.tcl)
#   RUN_DIR holds tokens.hex + out_tokens.txt (e.g. build/nano/rtl/run). Work files go to RUN_DIR/../gls/.
# PDK: $PDK_ROOT/sky130A (default ~/eda/pdk, fetched with ciel; see CONTINUE.md). Icarus Verilog, because the cell
# models use sequential UDPs, which Verilator does not support. ~15-20 min per token and ~9 GB here (+VCD: ~2.3 GB
# per token, and slower).
set -e
HERE=$(cd "$(dirname "$0")" && pwd); CHIP=$(cd "$HERE/../.." && pwd)
NET=$(readlink -f "$1"); RUN=$(cd "$2" && pwd); NTOK=${3:-4}; NGPIO=${4:-1}
PDK=${PDK_ROOT:-$HOME/eda/pdk}/sky130A/libs.ref
W=$RUN/../gls; mkdir -p $W
# the OpenRAM model prints every access (VERBOSE = 1): use a quiet copy
sed 's/parameter VERBOSE = 1/parameter VERBOSE = 0/' $PDK/sky130_sram_macros/verilog/sky130_sram_2kbyte_1rw1r_32x512_8.v > $W/sram_quiet.v
head -n $NTOK $RUN/tokens.hex > $W/tokens.hex
iverilog -g2012 -o $W/gls.vvp -s tb_caravel -DFUNCTIONAL -DUNIT_DELAY= \
  $PDK/sky130_fd_sc_hd/verilog/primitives.v $PDK/sky130_fd_sc_hd/verilog/sky130_fd_sc_hd.v \
  $W/sram_quiet.v "$NET" $CHIP/caravel/tb_caravel.sv
cd $W && vvp -n gls.vvp +NTOK=$NTOK +NGPIO=$NGPIO $GLS_ARGS | grep -v "^VCD" | tail -3
if diff -q <(head -n $NTOK $RUN/out_tokens.txt | cut -d' ' -f1) caravel_tokens.txt > /dev/null; then
  echo "GLS: $NTOK/$NTOK tokens match the golden-checked RTL run"
else echo "GLS: MISMATCH"; diff <(head -n $NTOK $RUN/out_tokens.txt | cut -d' ' -f1) caravel_tokens.txt | head; exit 1; fi
