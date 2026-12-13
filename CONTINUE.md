# Continuation notes: full-chip Verilog (stopped 2026-12-06 ~20:05)

## The request
"Apply this to Verilog so I can actually fabricate the chip (the 130nm and 2nm processes)."

I told you the full Nemotron 3 Nano can't be fabricated: it is far too large for SKY130, and 2nm has no public PDK.
You chose **RTL + SKY130 mini-model**:
- **Generic full-chip RTL.** The Nemotron configuration is verified in simulation; this is the 2nm hand-off package.
- **MOS-NanoH**, a 366k-param model with Nemotron's architecture, laid out on SKY130 for a ChipFoundry Caravel
  shuttle.

Full report so far: `docs/MOS-CHIP.md`. Its §5 (SKY130 P&R) is still to be filled in.

## Done and verified
- **Spec and tools**
  - spec / golden executor: `mos/chip/isa.py`
  - compiler: `mos/chip/compile_chip.py`
  - float reference: `mos/chip/fpref.py` (matches HF to 8e-7)
- **RTL:** `rtl/chip/*.sv`
  - units: matvec, vec, conv, ssm, attn, router
  - top: `mos_chip.sv`, plus `caravel/mos_caravel_core.sv`
  - documented in `rtl/chip/README.md`
- **MOS-NanoH**
  - trained: `experiments/nano/nano.safetensors`
  - chip images: `build/nano` (A8, the SKY130 build) and `build/nano_a16r`
  - RTL is **bit-exact** in Verilator, via both case-ROM and DPI-ROM builds (`rtl/chip/sim_chip.py`)
  - quality: chip loss 0.624 vs float 0.570; 93% top-1 agreement
- **Nemotron chip image:** `/mnt/sdcard/models/nemotron3-nano-mos-chip/`
  - built with `mos.chip.build_nemotron`: A16 activations, per-layer residual, per-head / per-group SSM scales
  - golden over 8 tokens: 75% top-1 agreement with the float model
  - **RTL bit-exact vs golden over 2 tokens with real weights** (DPI ROM reads the SD-card image, ~92M cycles per token)
- **Bug fixed:** `mos_lib.sv` rshr now returns 0 when shift ≥ width.
- **Final SKY130 synthesis** (`rtl/chip/sky130/synth.sh` → `out/1_synth.v`)
  - 395,016 cells, 4.51 mm²
  - VMEM is 77,680 enable-flops = 2.33 mm²

## Session 2026-12-07
- **pnr2 failed at detailed placement** (DPL-0036, 5,500 cells). Cause: 3_4 repair_design fixed 192k slew
  violations and inserted 39k buffers, raising utilization from 47% to 67% overall and 130–160% in the central block.
- **Fix:** `rtl/chip/sky130/respread.sh` + `respread.tcl` run an incremental global placement on the resized ODB at
  density 0.73 with no padding. The pre-respread ODB is backed up. 3_5 then passed with no violations.
- **`pnr.sh` step list corrected** to ORFS's real sequence, which includes the `.sdc` steps (`3_place.sdc`,
  `5_route.sdc`, `6_1_fill.sdc`, `6_final.sdc`) and `gds`.
- **CTS → GDS** running: log `rtl/chip/sky130/pnr4.log`.
- **Docs:** ARCH.md §10 and the NEMOTRON-ON-MOS.md notes are done (next step 2).

## In progress when stopped (older, 2026-12-06)
- **SKY130 place & route.** It was started with nohup and may still be running or finished.
  - Log: `rtl/chip/sky130/pnr2.log`. It had reached `3_5_place_dp`, after global placement converged.
  - Config: `rtl/chip/sky130/config.mk`. Die 2.90×3.50 mm (Caravel user area 2.92×3.52), density 0.66, 25 MHz SDC.
    `GPL_ROUTABILITY_DRIVEN/TIMING_DRIVEN=0`, because the routability-driven mode ran out of memory on 7.6 GB.
  - Runner: `pnr.sh`. It runs ORFS do-steps one by one, because ORFS-2024's recursive make re-runs its own synthesis.
    To resume from a given step:
    `cd rtl/chip/sky130 && STEPS="<step> ... 6_report" ./pnr.sh > pnr3.log 2>&1 &`
  - Step order: 3_5_place_dp 3_place 4_1_cts 4_cts 5_1_grt 5_2_fillcell 5_3_route 5_route 6_1_fill 6_final 6_report
  - Outputs: `~/eda/orfs-2024/flow/{results,reports,logs}/sky130hd/mos_nanoh/base/`; GDS is `results/.../6_final.gds`.
  - Check first: `grep "===\|ERROR\|Killed" rtl/chip/sky130/pnr2.log | tail`. If it was killed (error 137 = out of
    memory), consider lower `ROUTING_LAYER_ADJUSTMENT` or global-routing settings. Close other jobs first.

## Next steps
1. Finish P&R. Then:
   - copy the GDS, reports and `final_routing` image into `rtl/chip/sky130/out/`
   - record timing at 25 MHz, DRC, power and area in `docs/MOS-CHIP.md` §5
   - fix timing if needed (the clock can relax to 20 MHz)
2. Update `ARCH.md` with a short section pointing to `docs/MOS-CHIP.md`. Add a line to `docs/NEMOTRON-ON-MOS.md`.
3. Optional:
   - longer Nemotron golden eval (`build_nemotron --skip-calib --eval 32`, ~1 min/token)
   - look at layers 34/44 (17–20% per-layer error)
   - replace VMEM flops with sky130 OpenRAM macros (`~/eda/orfs-2024/flow/platforms/sky130ram`) to halve the area
4. Tapeout itself is your step: ChipFoundry `caravel_user_project` + LibreLane + precheck. See
   `rtl/chip/caravel/README.md`.

## Gotchas
- **`pgrep -f` / `pkill -f` self-match.** They match their own command line and kill the shell (exit 144). Use
  `pgrep -f "[x]yz"`, and only when the plain string doesn't appear anywhere else in that same command.
- **RAM is 7.6 GB.** Don't run Nemotron jobs (1–2.5 GB) alongside OpenROAD P&R (several GB).
- **Never touch the personal (non-model) folders on the SD card**. The user mounts the card
  (uid=1000) at `/mnt/sdcard`.
- **Unpickling Nemotron images** needs `__main__.LazyTensor` aliased. `sim_chip.py` already does this.

## Moving to another machine (2026-12-13)
P&R was stopped during `4_1_cts` (log `rtl/chip/sky130/pnr5.log`) so it can run on a bigger machine. The ORFS
intermediate ODBs (~260 MB each, in `~/eda/orfs-2024/flow/results/...`) are **not** in git, so the new machine
reruns P&R from the floorplan, starting from the committed synthesized netlist `rtl/chip/sky130/out/1_synth.v`.
Synthesis doesn't need to be rerun.

Setup on the new machine:
1. Clone the repo to `~/llm-asic`. The scripts use `$HOME/llm-asic`.
2. Install OpenROAD-flow-scripts at `~/eda/orfs-2024`. This machine used ORFS commit `19326a2` (2024-02-23) and
   OpenROAD `2.0-12381-g01bba3695` from a mamba env.
3. Create `~/eda/orfs-env.sh` that exports `FLOW_HOME`, `OPENROAD_EXE`, `OPENSTA_EXE`, `YOSYS_CMD`/`YOSYS_EXE`,
   `KLAYOUT_CMD` and `ORFS_MAKE_ARGS="TIME_CMD=env"`.
4. Recreate the venv (see README) and install `verilator` and `yosys`.

Run P&R:
- Prepare the results directory: run the lines in `full.sh` after `./synth.sh`.
- Run `STEPS="2_1_floorplan ... 3_4_place_resized" ./pnr.sh`, then `./respread.sh`. The respread is needed after
  3_4, or 3_5 fails with DPL-0036. `respread.sh` continues through GDS.
- With a lot more RAM, try `GPL_ROUTABILITY_DRIVEN=1` / `GPL_TIMING_DRIVEN=1` in `config.mk` instead of the respread
  workaround. On 7.6 GB, routability-driven placement ran out of memory.
- CTS has 81k sinks (the VMEM flops). That is the slow, memory-heavy step that was running when this machine stopped.
