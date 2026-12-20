# Local patches to OpenROAD-flow-scripts (commit 19326a2)

- `report_metrics_skip_clock_skew.patch`: `report_clock_skew` hangs for hours on this design's clock tree (the
  first, flop-VMEM layout had 81k sinks). With the patch the metric report skips it when `SKIP_CLOCK_SKEW_REPORT` is
  set (`~/eda/orfs-env.sh` sets it). Apply with `cd ~/eda/orfs-2024 && git apply <repo>/rtl/chip/sky130/orfs_patches/*.patch`.
- `orfs-env.sh.example`: the `~/eda/orfs-env.sh` all the scripts source (copy it there).
- `grt_antenna_margin.patch` (applied 2026-12-19; first used by layout `ps40`): `repair_antennas` after global routing takes
  `GRT_ANTENNA_ITERS` (default 5) and `GRT_ANTENNA_MARGIN` (percent, default 0) from the environment, so diodes can be
  inserted with headroom before detailed routing lengthens the wires (the vm3_40 layout had 452 antenna nets after
  detailed routing). Suggested: `GRT_ANTENNA_MARGIN=20 GRT_ANTENNA_ITERS=8`.
