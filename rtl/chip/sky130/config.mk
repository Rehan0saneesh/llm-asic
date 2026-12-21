# MOS-NanoH full chip (microcode engine + 363,520 hardwired INT4 weights) on SkyWater SKY130 (sky130_fd_sc_hd),
# hardened as the Caravel user-project macro (fits the 2.92 x 3.52 mm user area). VMEM is 5 OpenRAM SRAM macros
# (sky130_sram_2kbyte_1rw1r_32x512_8, fetched by ./get_sram.sh) in a column on the left (macro_place.tcl).
#   source ~/eda/orfs-env.sh && make -C $FLOW_HOME $ORFS_MAKE_ARGS DESIGN_CONFIG=$PWD/config.mk
CHIP := $(abspath $(dir $(DESIGN_CONFIG))/..)
GEN  ?= $(abspath $(CHIP)/../../build/nano/rtl/gen)
export DESIGN_NICKNAME = mos_nanoh
export DESIGN_NAME     = mos_caravel_core
export PLATFORM        = sky130hd
export VERILOG_FILES   = $(CHIP)/mos_lib.sv $(CHIP)/mos_matvec.sv $(CHIP)/mos_vec.sv $(CHIP)/mos_conv.sv \
                         $(CHIP)/mos_ssm.sv $(CHIP)/mos_attn.sv $(CHIP)/mos_router.sv $(CHIP)/mos_chip.sv \
                         $(GEN)/mos_chip_rom.sv $(CHIP)/caravel/mos_caravel_core.sv $(CHIP)/sky130/mos_vmem_sram.sv
export VERILOG_INCLUDE_DIRS = $(GEN)
export SDC_FILE        = $(CHIP)/sky130/constraint.sdc
export DIE_AREA        = 0 0 2900 3500
export CORE_AREA       = 20 20 2880 3480
# Monolithic-ROM s98k: 0.70 -> one ~1.5x1.5 mm weight-ROM hotspot (GRT 50.6k overflow gcells at iter 5);
# 0.45 + routability-driven was worse (81.4k, buffers 5.8k -> 19.3k). Hence the banked ROM (gen_chip.py):
# 256-word banks at 0.40 (+ layer adjustment 0.10, + RESPREAD at 0.40) route with zero GRT overflow.
export PLACE_DENSITY   ?= 0.40
export SYNTH_HIERARCHICAL = 0
export ABC_AREA        = 1
export TNS_END_PERCENT = 100
export SKIP_GATE_CLONING = 1
export GPL_ROUTABILITY_DRIVEN ?= 0
export GPL_TIMING_DRIVEN = 0

SRAM_DIR ?= $(HOME)/eda/sram/sky130_sram_macros/sky130_sram_2kbyte_1rw1r_32x512_8
export ADDITIONAL_LEFS = $(SRAM_DIR)/sky130_sram_2kbyte_1rw1r_32x512_8.lef
export ADDITIONAL_LIBS = $(SRAM_DIR)/sky130_sram_2kbyte_1rw1r_32x512_8_TT_1p8V_25C.lib
export ADDITIONAL_GDS  = $(SRAM_DIR)/sky130_sram_2kbyte_1rw1r_32x512_8.gds
# Standard-cell GDS from the PDK, not the older copy in the ORFS platform: its buf_16, a2111oi_0 and clkdlybuf4s18_1
# lack a poly extension over a contact (magic licon.8a, 5,819 errors in ps40). `override`: the platform sets it later.
PDK_ROOT ?= $(HOME)/eda/pdk
override GDS_FILES := $(PDK_ROOT)/sky130A/libs.ref/sky130_fd_sc_hd/gds/sky130_fd_sc_hd.gds $(ADDITIONAL_GDS)
export GDS_FILES
# Global-route layer adjustment (platform fastroute.tcl hardwires 0.2)
export ROUTING_LAYER_ADJUSTMENT ?= 0.10
# per-layer overrides for fastroute.tcl: met1 also carries the rails and most pin access
export ROUTING_LAYER_ADJUSTMENTS ?= met1:0.30 met2:0.20
# cell padding (sites per side): 0 (platform DPL default) left detailed routing at 500k+ met1 shorts in the dense
# ROM banks; 2 converged to ~140 and stalled; 3 is the tapeout setting. run_pnr_full.sh exports the same defaults
# so respread.tcl (run outside make) pads identically.
export CELL_PAD_IN_SITES_GLOBAL_PLACEMENT ?= 3
export CELL_PAD_IN_SITES_DETAIL_PLACEMENT ?= 3
export FASTROUTE_TCL = $(CHIP)/sky130/fastroute.tcl
export MACRO_PLACEMENT_TCL = $(CHIP)/sky130/macro_place.tcl
export MACRO_PLACE_HALO    = 10 10
export MACRO_PLACE_CHANNEL = 20 20
export PDN_TCL = $(CHIP)/sky130/pdn.tcl
# post-detailed-route antenna check (ORFS only checks the global routes)
export POST_DETAIL_ROUTE_TCL = $(CHIP)/sky130/antenna_dr.tcl
