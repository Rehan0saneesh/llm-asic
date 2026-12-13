# Re-spread cells after 3_4 repair_design: the resizer's buffering/upsizing raised utilization 47%->67% overall and
# 130-160% locally in the central matvec/ROM region, which made 3_5 detailed placement fail (DPL-0036).
# Incremental Nesterov placement at a density above the post-resize utilization redistributes them.
set R $::env(HOME)/eda/orfs-2024/flow/results/sky130hd/mos_nanoh/base
read_db $R/3_4_place_resized.odb
global_placement -incremental -density 0.73 -pad_left 0 -pad_right 0
write_db $R/3_4_place_resized.odb
exit
