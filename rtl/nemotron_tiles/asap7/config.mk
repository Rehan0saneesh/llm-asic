# ASAP7 flow for a 16x16 tile of REAL Nemotron 3 Nano weights (attention q_proj), from the compiled ROM image.
# ASAP7 is a predictive 7nm-class FinFET PDK (no fab). It is the most advanced node with an open, OpenROAD-
# supported kit; 3nm figures are projected from these results (see rtl/tt/synth_cells.py, ../RESULTS.md).
export DESIGN_NICKNAME = nemo_q16
export DESIGN_NAME     = tt_um_mos_matvec
export PLATFORM        = asap7
export VERILOG_FILES   = $(abspath $(dir $(DESIGN_CONFIG))/src/mos_core.sv) \
                         $(abspath $(dir $(DESIGN_CONFIG))/src/tt_um_mos_matvec.sv)
export SDC_FILE        = $(abspath $(dir $(DESIGN_CONFIG))/../../tt/flow/asap7/constraint.sdc)
export CORE_UTILIZATION = 40
export PLACE_DENSITY   = 0.70
export SYNTH_HIERARCHICAL = 0
