# MOS-NanoH full chip (microcode engine + 363,520 hardwired INT4 weights) on SkyWater SKY130 (sky130_fd_sc_hd),
# hardened as the Caravel user-project macro (fits the 2.92 x 3.52 mm user area).
#   source ~/eda/orfs-env.sh && make -C $FLOW_HOME $ORFS_MAKE_ARGS DESIGN_CONFIG=$PWD/config.mk
CHIP := $(abspath $(dir $(DESIGN_CONFIG))/..)
GEN  ?= $(abspath $(CHIP)/../../build/nano/rtl/gen)
export DESIGN_NICKNAME = mos_nanoh
export DESIGN_NAME     = mos_caravel_core
export PLATFORM        = sky130hd
export VERILOG_FILES   = $(CHIP)/mos_lib.sv $(CHIP)/mos_matvec.sv $(CHIP)/mos_vec.sv $(CHIP)/mos_conv.sv \
                         $(CHIP)/mos_ssm.sv $(CHIP)/mos_attn.sv $(CHIP)/mos_router.sv $(CHIP)/mos_chip.sv \
                         $(GEN)/mos_chip_rom.sv $(CHIP)/caravel/mos_caravel_core.sv
export VERILOG_INCLUDE_DIRS = $(GEN)
export SDC_FILE        = $(CHIP)/sky130/constraint.sdc
export DIE_AREA        = 0 0 2900 3500
export CORE_AREA       = 20 20 2880 3480
export PLACE_DENSITY   = 0.66
export SYNTH_HIERARCHICAL = 0
export ABC_AREA        = 1
export TNS_END_PERCENT = 100
export SKIP_GATE_CLONING = 1
export GPL_ROUTABILITY_DRIVEN = 0
export GPL_TIMING_DRIVEN = 0
