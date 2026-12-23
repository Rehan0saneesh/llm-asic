# Finished layouts of mos_caravel_core (SKY130, 2.9 x 3.5 mm)

**Pre-silicon, not ready to manufacture.** None has been through ChipFoundry's precheck or the Caravel wrapper
hardening. ps40_v2 is the tapeout candidate: ps40 with the antennas, the fast-corner hold margin and the power pins fixed.

![ps40_v2 layout](ps40_v2/layout.png)

| | ps40_v2 | ps40 | vm3_40 |
|---|---|---|---|
| Design | PIPE = 1, on-chip sampler | PIPE = 1, on-chip sampler | PIPE = 0, no sampler (the layout documented in docs.pdf) |
| Power-to-ground short check | pass | pass | pass |
| LVS (SRAMs as black boxes) | match | match | match |
| Magic DRC (SRAMs excluded) | 0 errors | 0 errors | 0 errors |
| Gate-level simulation | 3/3 tokens | 3/3 tokens | 4/4 before its last re-route |
| f_max slow / typical corner | 17.8 / 34.4 MHz | 17.8 / 34.4 MHz | 14.7 / 27.9 MHz |
| Worst hold slack, fast corner | +0.17 ns | +0.016 ns | +0.003 ns |
| Antenna-violating nets | 0 (779 diodes added) | 623 | 665 |
| Top-level power pins | VDD, VSS (met4/met5 straps) | none | none |

ps40_v2 was made from ps40 without re-routing anything: `../ant_stub.py` places each antenna diode into a filler place next
to the gate (or along the gate's net) and joins it with a short met1/met2 stub, spacing-checked against all metal;
`../ant_stub.tcl` applies the plan, `../ant_check.py` re-checks every stub against the result. `../finish_eco.tcl` swaps 9
hold-path delay cells in place for slower ones of the same footprint and adds the VDD/VSS pins, which the Caravel
wrapper must connect to vccd1/vssd1.

Each folder holds the GDS and gate-level netlist (`xz -dk <file>`; the GDS is ~366 MB unpacked), the LVS and DRC
results, the corner timing (`setup_ws` / `hold_ws` in ns at a 40 ns clock) and SHA-256 sums of the packed files.
Checks: `../signoff.sh`. The vm3_40 layout described by commit 9ee1b1d had a power-to-ground short; do not use it.
