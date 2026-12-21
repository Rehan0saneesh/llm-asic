# Finished layouts of mos_caravel_core (SKY130, 2.9 x 3.5 mm)

**Pre-silicon, not ready to manufacture.** Both have open antenna violations, almost no fast-corner hold margin, no
top-level power pins, and have not been through ChipFoundry's precheck.

| | ps40 | vm3_40 |
|---|---|---|
| Design | PIPE = 1, on-chip sampler | PIPE = 0, no sampler (the layout documented in docs.pdf) |
| Power-to-ground short check | pass | pass |
| LVS (SRAMs as black boxes) | match | match |
| Magic DRC (SRAMs excluded) | 0 errors | 0 errors |
| f_max slow / typical corner | 17.8 / 34.4 MHz | 14.7 / 27.9 MHz |
| Worst hold slack, fast corner | +0.016 ns | +0.003 ns |
| Antenna-violating nets | 623 | 665 |

Each folder holds the GDS and gate-level netlist (`xz -dk <file>`; the GDS is ~366 MB unpacked), the LVS and DRC
results, the corner timing (`setup_ws` / `hold_ws` in ns at a 40 ns clock) and SHA-256 sums of the packed files.
Checks: `../signoff.sh`. The vm3_40 layout described by commit 9ee1b1d had a power-to-ground short; do not use it.
