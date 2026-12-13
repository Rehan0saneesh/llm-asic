# OpenROAD-flow-scripts config — THEORETICAL / FUTURE-REFERENCE version.
# ASAP7 is a predictive 7nm-class FinFET PDK (no fab). It is the most advanced node with an open, OpenROAD-
# supported kit; 3nm figures are projected from these results (see rtl/tt/synth_cells.py, ../RESULTS.md).
export DESIGN_NICKNAME = mos_matvec
export DESIGN_NAME     = tt_um_mos_matvec
export PLATFORM        = asap7
export VERILOG_FILES   = $(abspath $(dir $(DESIGN_CONFIG))/../../src/mos_core.sv) \
                         $(abspath $(dir $(DESIGN_CONFIG))/../../src/tt_um_mos_matvec.sv)
export SDC_FILE        = $(abspath $(dir $(DESIGN_CONFIG))/constraint.sdc)
export CORE_UTILIZATION = 40
export PLACE_DENSITY   = 0.70
export SYNTH_HIERARCHICAL = 0
