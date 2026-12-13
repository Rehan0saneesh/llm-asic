# OpenROAD-flow-scripts config — REALISTIC version: SkyWater SKY130 (130 nm), sky130_fd_sc_hd cells.
# Die = Tiny Tapeout 2x2 tile footprint (pre-layout synthesis says ~3.0 tiles of cells at 60% utilisation).
# Run:  make -C $ORFS/flow DESIGN_CONFIG=$PWD/sky130/config.mk
export DESIGN_NICKNAME = mos_matvec
export DESIGN_NAME     = tt_um_mos_matvec
export PLATFORM        = sky130hd
export VERILOG_FILES   = $(abspath $(dir $(DESIGN_CONFIG))/../../src/mos_core.sv) \
                         $(abspath $(dir $(DESIGN_CONFIG))/../../src/tt_um_mos_matvec.sv)
export SDC_FILE        = $(abspath $(dir $(DESIGN_CONFIG))/constraint.sdc)
export DIE_AREA        = 0 0 334.88 225.76
export CORE_AREA       = 5.52 10.88 329.36 214.88
export PLACE_DENSITY   = 0.60
export SYNTH_HIERARCHICAL = 0
