# Continuation notes: full-chip Verilog (last updated 2026-12-14 ~01:15)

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
**Superseded:** see "Current state and what to do next (2026-12-14)" at the end of this file.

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

## New machine set up (2026-12-13)
WSL2 Ubuntu 26.04, 31 GB RAM, 12 cores. Repo at `~/llm-asic/llm-asic`. `pnr.sh` / `respread.sh` now locate
themselves (no more hard-coded `$HOME/llm-asic`).
- Toolchain under `~/eda`, all user-space (no sudo):
  - `~/eda/bin/micromamba` with `MAMBA_ROOT_PREFIX=~/eda/mamba`
  - env `openroad`: litex-hub `openroad=2.0_12381_g01bba3695` + yosys 0.38. Needs channels
    `litex-hub conda-forge defaults` (old libboost) plus `fmt=8` (libfmt.so.8).
  - env `klayout`: conda-forge klayout 0.30.14
  - ORFS cloned at `~/eda/orfs-2024`, commit `19326a2`
  - `~/eda/orfs-env.sh`: as described above
- P&R rerun from the floorplan with the unchanged `config.mk` + respread path, via `rtl/chip/sky130/run_pnr_full.sh` (copy at `~/eda/runs/run_pnr.sh`)
  (= full.sh minus synth, pnr.sh to 3_4, respread, then through GDS). `SKIP_PREP=1 STEPS="..."` resumes.
  Log: `~/eda/runs/pnr6.log`. The floorplan reproduced 4.51 mm² at 46%.

## P&R result on the new machine (2026-12-13): routing does not close
- **Timing:** the 25 MHz target is impossible. The SSM state update (`mos_ssm.sv` l.52–63: dt·x·B·Mb, three
  runtime barrel shifters, s·dA, sat, VMEM write) is one combinational cycle of ~71 ns after placement
  (WNS −31 ns at 40 ns). `constraint.sdc` is now **100 ns / 10 MHz**: WNS 0, worst slack +28.6 ns after CTS
  (so f_max ≈ 14 MHz). Pipelining that chain would be needed for 25 MHz.
- **CTS:** completes (81,370 sinks → 7,015 clusters, 7,717 clock buffers, depth 9–10). ORFS's
  `report_clock_skew` hung >1.5 h, so `~/eda/orfs-2024/flow/scripts/report_metrics.tcl` is patched to skip it when
  `SKIP_CLOCK_SKEW_REPORT` is set (set in `~/eda/orfs-env.sh`). Post-CTS power estimate: 62 mW at 10 MHz.
- **Global routing fails on capacity.** 219k overflowing gcells at iteration 5 and 213.5k at iteration 10
  (−2.5%), spread **uniformly** across the die (~10k per 0.5 mm tile), so it isn't a hotspot. Placed HPWL is ≈53 m;
  usable track length after PDN blockages is roughly 55–60 m. Layer adjustment is already only 0.2. The design needs
  roughly half the wiring. The run was stopped. `4_cts.odb` is kept in `~/eda/orfs-2024/flow/results/.../base/`
  (resume: `SKIP_PREP=1 STEPS="5_1_grt ..." ./run_pnr_full.sh`).
- Where the area and wires are: VMEM = 77,680 `edfxtp` flops (2.33 mm², 52% of cells) + ~13k `mux4_2` read mux
  (0.30 mm²) on a combinational-read 77k-bit array. The rest (~1.9 mm²) is the hardwired weight ROM logic and the
  engines. The resizer adds 39.5k buffers (192k slew nets), mostly on VMEM broadcast nets.
- Options (a decision for the user): (a) latch-based VMEM (half the area, no 77k clock sinks, same combinational
  read, RTL-local change); (b) OpenRAM macros (`sky130_sram_1rw1r_128x256_8` is 1.14×0.63 mm for 32 kbit, so ~3
  macros ≈ same area as the flops, but no flop wiring or clock tree; needs a synchronous-read change in every unit
  + re-verification); (c) a smaller model.

## Current state and what to do next (2026-12-14)
The user chose to put VMEM in **SRAM macros** and asked for a full write-up PDF (`docs.pdf`).
Both are done, but **SKY130 global routing still does not close**. Nothing has been committed yet: everything below
is in the working tree.

### Done this session (verified)
- **VMEM in OpenRAM SRAM (`mos_chip` parameter `VM_SRAM`)**
  - `VM_SRAM=0` is the default (flop VMEM, unchanged behaviour; Nemotron simulation uses it).
  - `VM_SRAM=1` is the Caravel build. VMEM is 5 x `sky130_sram_2kbyte_1rw1r_32x512_8`, byte-packed
    (`rtl/chip/sky130/mos_vmem_sram.sv`).
  - Sequencer and units run on `gclk` (`mos_icg` clock gate in `mos_lib.sv`), which passes every 2nd clk edge.
    Cycle A: the SRAM latches the read address. Cycle B: data is valid, the units update and the SRAM latches the
    write. Unit RTL is unchanged.
  - start/seq_reset/tok_in are held until the next gclk edge. `done` and `dbg_ins_done` are one clk wide.
  - `caravel/mos_caravel_core.sv` instantiates `mos_chip #(.VM_SRAM(1))`.
- **Verification (all pass)**
  - `sim_chip.py build/nano/image.pkl` (flop): BIT-EXACT, 61,906 clk/token.
  - `sim_chip.py ... --sram`: BIT-EXACT, 123,813 clk/token. VMEM is read from the SRAM sim model
    `sky130/sim/sky130_sram_2kbyte_1rw1r_32x512_8.sv` (package `mos_sram_sim`).
  - `caravel/run_tb_caravel.sh <build dir>`: the Caravel core over Wishbone (random phases) + GPIO matches 64/64
    tokens. New files: `caravel/tb_caravel.sv`, `run_tb_caravel.sh`.
  - `tb_chip.sv` now reads VMEM through `vmw()`, with `TB_VM_SRAM` selecting the source.
- **Synthesis** (`sky130/synth.sh`, ~15 min): 1.58 mm² of standard cells (was 4.51), 241,621 cells, 5 macros, 1 ICG.
  - `out/1_synth.v` is regenerated (SRAM build).
  - The macro comes from `sky130/get_sram.sh` (efabless/sky130_sram_macros -> `~/eda/sram`).
- **P&R setup**
  - `config.mk`: ADDITIONAL_LEFS/LIBS/GDS, `macro_place.tcl` (column of 5 macros on the left edge), `pdn.tcl`
    (platform PDN + vccd1/vssd1). The power-grid check reports VDD and VSS fully connected.
  - `run_pnr_full.sh` does the respread only when `RESPREAD=1`.
- **Timing / SDC** (`constraint.sdc`, now **10 MHz**)
  - gclk is a generated clock (`-edges {1 2 5}`), plus a multicycle 2 on the SRAM write-port pins. They are
    collected by a regexp loop, because `get_pins -hierarchical` missed `csb0`/`wmask0` on these escaped names.
  - 20 MHz failed by 9.5 ns. OpenRAM drives dout after the **falling** edge, so logic fed by read data gets only
    **half a period**; the worst such path (vec LUT -> write port) is ~34.5 ns.
  - At 10 MHz, CTS closed with worst slack +15.5 ns. The clock tree has 77 + 3,596 sinks (was 81k).
- **Docs**
  - `docs.pdf` (15 pages) is built by `docs/make_docs_pdf.py`. Its figures are in `docs/fig/`, and P&R numbers come
    from `docs/pnr_results.json` via `sky130/collect_results.py`.
  - The current `docs.pdf` and `pnr_results.json` are an **interim** build: the P&R fields show n/a/nan, and §7.3
    has no final results. Regenerate once P&R gives final numbers.
  - The text describes the 10 MHz retarget and the half-period read path. It does **not yet** describe the routing
    failure of the SRAM build, so §1/§7.3/§9 must be updated with the findings below.
  - `rtl/chip/README.md` and `caravel/README.md` are updated (VM_SRAM, `--sram`, 10 MHz, ~80 tok/s).

### Key finding: routing fails with SRAM VMEM too (the earlier VMEM diagnosis was wrong)
- Run with PLACE_DENSITY 0.45 + GPL_ROUTABILITY_DRIVEN=1 (reports saved in `~/eda/runs/sram_d045/`):
  - placement: 56,712 repair buffers on 126k nets; 5.45 mm² placed (55%)
  - global routing: 290k -> 283k overflowing gcells (iterations 5 -> 10), uniform over the die
- Per-net analysis of `4_cts.odb` (`~/eda/runs/sram_d045/nets.csv`: name, fanout, HPWL, driver):
  - total HPWL is **72.6 m** against ~55–60 m of usable tracks
  - nets driven by repair buffers account for 49.6 m
  - fanout 5–16 nets average 0.8 mm
  - so the wire demand comes from the **hardwired weight ROM logic** (random logic with die-wide address/decode
    nets), made worse by the low density and routability inflation spreading it
- **Running now / when interrupted:** re-place from the floorplan with PLACE_DENSITY 0.70 and routability-driven off
  (`config.mk` is already changed). Log: `~/eda/runs/pnr10.log`, steps through `3_place.sdc` only.
  - Global placement gives 3.15 mm² (32%) -> resize: 31,431 buffers -> 4.65 mm² (47%). That's much better than
    56.7k buffers.
  - `3_5_place_dp` had been running 17+ min at 01:15, which suggests DPL trouble. If it fails with DPL-0036, rerun
    with `RESPREAD=1` (respread.tcl uses density 0.73; it may need ~0.6 here).

### What to do next
1. **Finish the density-0.70 experiment.**
   - If 3_5 passes, measure HPWL (the `nets.csv` dump method: `wl.tcl` reading the odb, getNets / ITerms bbox).
   - Then resume: `SKIP_PREP=1 STEPS="4_1_cts 4_cts 5_1_grt 5_2_fillcell 5_3_route 5_route 5_route.sdc 6_1_fill
     6_1_fill.sdc 6_final.sdc 6_report gds" ./run_pnr_full.sh`, and watch the `congestion-*.rpt` violation counts
     (`grep -c ^violation`).
   - Routing needs HPWL well below ~55 m.
2. **If routing still fails, take this to the user (their decision).** Options, roughly by effort:
   - (a) **Smaller model.** Retrain MOS-NanoH with roughly half the weights (~180k); `experiments/nano/`, ~1 h CPU
     training. Then `build_nano`, `sim_chip --sram`, synth, P&R. This is the most likely fix.
   - (b) **Banked ROM generation.** Split `mos_wrom` by high address bits so each bank's decode stays local, plus
     an output mux; possibly hierarchical synthesis with ROM regions. Unknown benefit, and each try costs
     ~15 min synth + ~30 min placement.
   - (c) **OpenFrame.** ChipFoundry's larger OpenFrame user area is ~1.5x Caravel's (verify the current size).
   - (d) **OpenRAM ROM macro.** OpenRAM's newer ROM generator, if usable on SKY130 (unverified, risky).
3. **When P&R is final**
   - Run `.venv/bin/python rtl/chip/sky130/collect_results.py`, which copies the GDS/reports to `sky130/out/pnr/`
     and writes `docs/pnr_results.json` + the floorplan figure data.
   - Update `docs/make_docs_pdf.py` text (§1 summary, §7.3, §9 issues: add the routing finding or its fix).
   - Rerun `.venv/bin/python docs/make_docs_pdf.py`, render the pages (pypdfium2) and check the layout.
   - Update `docs/MOS-CHIP.md` §5 (it still describes the flop run at 10 MHz).
4. **Commit** once the user agrees (nothing is committed yet). Don't commit `rtl/chip/build/` outputs.

### Environment notes (additions)
- venv `.venv` (Python 3.14) has numpy, reportlab, pypdf, matplotlib and pypdfium2.
- ORFS patch in `~/eda` (not in the repo): `scripts/report_metrics.tcl` skips report_clock_skew when
  `SKIP_CLOCK_SKEW_REPORT` is set (set in `~/eda/orfs-env.sh`).
- Mid-flow clock change: ORFS re-reads `results/.../<step>.sdc` at each step. Editing `3_place.sdc` and resuming
  with SKIP_PREP worked for the 20 -> 10 MHz switch.
- **pgrep/pkill self-match bit again:** `kill $(pgrep -f "[r]un_pnr_full.sh")` in the same command line that
  later runs `./run_pnr_full.sh` kills your own shell (exit 144). Kill by PID in a separate command.

## Session 2026-12-14 (midday): density 0.70 + respread — routing still fails, decision needed
- The pnr10 run had died in `3_5_place_dp` (machine restart). Rerun: 3_5 on the unrespread 0.70 placement ran
  >35 min with no output (the cells were packed at 0.70 by GPL, then resize +48% area -> locally >100%).
- **Fix that worked:** `respread.tcl` (now `RESPREAD_DENSITY`, default 0.70) on `3_4_place_resized.odb`: legalizes in
  2 s, max displacement 31 um. Then ORFS 3_5 3 min, CTS clean: **worst slack +16.3 ns, TNS 0 at 10 MHz**.
  (The ODB swap was done by hand; `RESPREAD=1 ./run_pnr_full.sh` does the same from scratch.)
- New `sky130/wl.tcl` (ODB=.. OUT=.. openroad wl.tcl): per-net HPWL CSV + total.
  - d0.45 routability-driven: 72.6 m (buffer-driven nets 50 m)
  - d0.70, pre-respread: 38.7 m (buffer-driven 22 m); after respread: 48.8 m (DPL legalized)
- **Global routing (pnr12.log):** 212,956 -> 207,139 violations at iterations 5 -> 10 (-2.7%); stopped.
  So cutting HPWL by a third did not change the overflow -> the "55-60 m of tracks" estimate was wrong.
  - GRT derated resources (met1..met5, 6.9 um gcells) sum to 6.5M edges ~ **45 m usable**; Steiner routing of
    48.8 m HPWL needs well over that. The platform adds a flat 0.2 layer adjustment (worth ~15% at most).
  - congested gcell edges (~44% of all) average capacity 17.7 vs usage 49.9 (2.8x); ~24k are at capacity 0
    (macro column / edges).
  - Reports kept in `~/eda/runs/sram_d070rs/`. Results dir currently holds the respread 3_4 + 3_5..4_cts ODBs.
- **Root cause:** the 363,520 int4 weights (1.45 Mbit) hardwired as standard-cell case-ROM logic. Its wire demand is
  ~2x the routable capacity of the Caravel user area no matter how it's placed.
- **Asked the user** to choose: smaller model (recommended), OpenFrame, or banked-ROM experiments.

## User decision (2026-12-14 ~12:35): archive the 366k model, build a smaller one
### The 366k model (MOS-NanoH "h366k") is saved for the future
- weights/config/logs: `experiments/nano/h366k/` (git mv from `experiments/nano/`)
- chip image + verified RTL run: `build/nano_h366k/` (was `build/nano`). `build/nano_a16`, `nano_a16r`, `nano_chk` are
  also h366k builds (A16 / per-layer-residual variants), left as they were.
- SRAM-VMEM synthesis (1.58 mm2, 241,621 cells, 5 macros): `rtl/chip/sky130/out/h366k/1_synth.v.gz`, `synth_stat.txt`,
  `synth.ys`; d0.70+respread placement/CTS reports (`3_detailed_place.rpt`, `4_cts_final.rpt`).
- To revive it: `MOS_NANO_DIR=experiments/nano/h366k .venv/bin/python -m mos.chip.build_nano --out build/nano_h366k`.
  It needs ~2x more routing than Caravel offers; candidates for the future are a larger die (OpenFrame or a bigger
  shuttle), a ROM macro / via-programmed ROM, or a finer node.
### Smaller model "s98k" (the new tapeout candidate)
- `experiments/nano/nano_config.py` now has `PRESETS` (`h366k`, `s98k`; default `s98k`). `train_nano.py --preset --out`.
  s98k: hidden 64, Mamba 4 heads x 16 (2 groups, state 8), attention 4 heads x 16 (1 KV head), MoE 4 experts x 32
  (top-2) + shared 64. 98,048 matrix params (27% of h366k); chip image 97,280 weights.
- `build_nano.py` reads the corpus/vocab from `experiments/nano` (CORPUS) regardless of `MOS_NANO_DIR`.
- `synth.sh`: `SYNTH_OUT=dir` overrides the output directory.
- The torch/transformers stack was missing on this machine: installed into `.venv` (torch 2.15.0+cpu, transformers 5.26.0).
- Smoke test (1-min model, `/tmp/nano_smoke`): build_nano OK; `sim_chip.py` flop + `--sram` both BIT-EXACT,
  19.1k / 38.2k clk per token; VMEM 3,786 words -> **3 SRAM macros** (was 5). No RTL changes needed.
- Running: 60-min training (`experiments/nano/train.log`) and an early synthesis of the smoke image
  (`/tmp/nano_smoke/synth`) for a first routability check.
### Plan
1. After training: `.venv/bin/python -m mos.chip.build_nano` (-> `build/nano`), sim_chip flop + `--sram`,
   `caravel/run_tb_caravel.sh build/nano`.
2. `./synth.sh` (-> out/1_synth.v), then `RESPREAD=1 ./run_pnr_full.sh` (PLACE_DENSITY 0.70), with the die still at
   2.90 x 3.50. Watch the `congestion-*.rpt` counts.
3. collect_results.py, docs (make_docs_pdf.py, MOS-CHIP.md §5, READMEs: model size, tok/s), then commit when the user agrees.

## Session 2026-12-14 afternoon: s98k + QAT + banked weight ROM -> SKY130 global route CLOSES
### Model
- s98k float training (60 min, 51k steps): val 0.800. Kept in `experiments/nano/s98k_fp/`. Chip (int4) loss was
  0.973 (81% top-1 agree): small models lose much more to int4 than h366k did. A16 / per-layer-residual barely helped
  (0.951), so the loss is from the weights.
- **QAT** (`train_nano.py --init experiments/nano/s98k_fp --qat --minutes 20 --lr 1e-3 --warmup 100`): FakeQuant is
  `mos.numerics.quantize_weights_grouped` in torch (STE) on every matrix the compiler quantizes; saves float latent
  weights -> `experiments/nano/` (the tapeout model). build_nano (`build/nano`): **chip loss 0.790, fp 0.747,
  chip acc 77.4%, top-1 agree 88.7%** (h366k chip 0.624).
- RTL verified for the QAT image: flop 16 tok and `--sram` 64 tok BIT-EXACT (`build/nano/rtl`, mean 46.0k clk/token
  over 64 tokens -> ~217 tok/s at 10 MHz); `caravel/run_tb_caravel.sh` 16/16.
### Why it didn't route, and the fix
- Synthesis per module (synth.log) for s98k: mos_wrom 46.8k cells, engines ~130k (ssm 34.6k, attn 29k, matvec 17.6k,
  vec 17k, router 11k, conv 8.9k). So the h366k "ROM is everything" story was only half right.
- s98k monolithic ROM @0.70: GRT 50.6k (iter 5), a hotspot at x 1.5-2.5, y 1-3 mm = the weight ROM (located via
  `u_chip.u_mv.w_addr/w_data` net bboxes). @0.45 + routability: 81k (buffers 5.8k -> 19.3k). Total HPWL is only
  ~6-7.5 m in every s98k variant: the problem is **local** wire density in the ROM cluster.
- **Banked ROM** (`gen_chip.py banked_rom`, `--wrom-bank-aw` / `$MOS_WROM_BANK_AW`, default now **8**): separate
  module per bank -> separate ABC run, no cross-bank sharing, placer can spread the banks. Bit-exact.
  - bank 10 (12 x 1024 words): @0.70 28.0k -> 26.9k; @0.70 adj 0.1 24.4k; @0.50 adj 0.1 17.9k -> 16.3k (stalls)
  - **bank 8 (48 x 256 words, 179,053 cells, 1.197 mm2) @0.40, ROUTING_LAYER_ADJUSTMENT 0.10: 502 -> 62 -> 6 ->
    0 overflow.** Final GRT: 13.6 m wire, 18.6% track usage. CTS before it: clean at 10 MHz.
- Scripts: `run_pnr_full.sh` takes `FLOW_VARIANT` (parallel runs in separate ORFS dirs), `NETLIST`, `RESPREAD`,
  `RESPREAD_DENSITY`; config.mk has `PLACE_DENSITY ?=`, `GPL_ROUTABILITY_DRIVEN ?=`, `ROUTING_LAYER_ADJUSTMENT ?=`
  (own `fastroute.tcl`). **config.mk defaults are still 0.70 / 0.2** -> set them to the winning 0.40 / 0.10 once
  the run finishes.
- `rtl/chip/sky130/out/1_synth.v` (+ stat, synth.ys) = the s98k QAT bank-8 netlist (from /tmp/s98k_qat_b8).
- Running: `FLOW_VARIANT=qb8_d040_a10` (log `~/eda/runs/pnr17_qb8_d040_a10.log`), detailed route -> GDS.
  Results in `~/eda/orfs-2024/flow/results/sky130hd/mos_nanoh/qb8_d040_a10/`. collect_results.py probably assumes `base`.

### Detailed routing (2026-12-14 evening)
- pnr17 (`qb8_d040_a10`: bank 8, d0.40, adj 0.10, GRT 0 overflow, GRT slack +16.0 ns): TritonRoute iteration 0
  668,105 violations (met1 shorts 348k, met2 shorts 126k; met1/met2 carry 8.5 m of 10.5 m wire), iteration 1
  504,077 (met1 shorts still 337k), ~1 h per iteration at ~17 GB RSS. Not converging -> stopped. Log copy:
  `~/eda/runs/qb8_d040_a10_dr/`.
  Diagnosis: pin access. Platform DPL padding is 0 sites (cells abut) and respread.tcl used pad 0; dense ROM banks.
- pnr18 (`qb8_d030_L`: d0.30, met1 0.45 / met2 0.25 adjustments): GRT 1597 -> 635 -> 380 -> 196 -> 708 -> 313
  at iteration 30 -> GRT-0119 (small hotspot x 1.5-2.5, y 0.5-1.5 mm).
- `fastroute.tcl` now takes `ROUTING_LAYER_ADJUSTMENTS="met1:0.3 met2:0.2"`; respread.tcl pads with
  `CELL_PAD_IN_SITES_GLOBAL_PLACEMENT` (default 0).
- Running: pnr19 `qb8_d040_pad`: d0.40, CELL_PAD_IN_SITES_GLOBAL/DETAIL_PLACEMENT=2, adj 0.10 + met1 0.30 / met2 0.20,
  through 5_1_grt (log `~/eda/runs/pnr19_qb8_d040_pad.log`). If GRT closes, continue with
  `SKIP_PREP=1 FLOW_VARIANT=qb8_d040_pad <same env> STEPS="5_2_fillcell 5_3_route ..." ./run_pnr_full.sh`.
- **pnr19/pnr20 `qb8_d040_pad` (cell padding 2 sites GPL+DPL, d0.40, adj 0.10 + met1 0.30/met2 0.20):**
  GRT 34 -> 1 -> 0 overflow, slack +16.1 ns. DR (log `~/eda/runs/pnr20_qb8_d040_pad_route.log`):
  269,023 / 132,920 / 126,110 / 36,470 / 19,802 / 14,035 / 11,069 / 9,438 / 7,012 / 5,426 / 2,094 / 1,146 / 870 /
  557 / 463 / 423 / 404 (iterations 0-16), ~5-25 min each. **Padding was the DR fix** (met1 shorts 348k -> 104k at iter 0).
  The remaining ~400 (met1 shorts) sit in one ~200x120 um spot at x 2.0-2.16, y 1.08-1.20 mm: 30% local util, 226
  `diode_2` antenna diodes + o21ai/a21oi mux logic -> probably the 48-bank ROM output mux (48x32 long nets converge).
  If DR stalls: make the bank mux two-level (local per group of banks) in gen_chip.py banked_rom, or pad/blockage there.

## WHERE WE STOPPED (2026-12-15 ~02:40) — start here tomorrow
### Running overnight (left on purpose)
- **pnr22**: detailed route -> GDS of variant `qb8_d040_pad3` (s98k QAT, 48-bank ROM, PLACE_DENSITY 0.40,
  CELL_PAD_IN_SITES_GLOBAL/DETAIL_PLACEMENT=3, ROUTING_LAYER_ADJUSTMENT 0.10 + met1 0.30 / met2 0.20, respread 0.40).
  GRT 0 overflow, slack +15.4 ns. Log `~/eda/runs/pnr22_qb8_d040_pad3_route.log`; ORFS dirs `.../mos_nanoh/qb8_d040_pad3/`.
  DR so far: 228,734 / 108,268 / 103,064 / 21,660 / 7,623 (iter 0-4); pnr20 (pad 2) had 19,802 at iter 4 and stalled
  at ~137-140 from iter ~22 (log + iter-25 DRC report kept in `~/eda/runs/qb8_d040_pad_dr/`).
  Check: `grep -E "Number of violations|^=== |make: \*\*\*" ~/eda/runs/pnr22_qb8_d040_pad3_route.log | tail`
  Stop it if needed: `pgrep -f "[r]un_pnr_full.sh"`, then kill that PID and the openroad/make children (separate command!).
### Next steps
1. If pnr22 reaches 0 (or a handful of) DRC violations and GDS: 
   `FLOW_VARIANT=qb8_d040_pad3 .venv/bin/python rtl/chip/sky130/collect_results.py` (copies GDS/reports to
   `sky130/out/pnr/`, writes `docs/pnr_results.json`), then `.venv/bin/python docs/make_docs_pdf.py`, render pages with
   pypdfium2 and check them. Replace `PNR_FINAL` in `docs/MOS-CHIP.md` §5.2 with the final DR/timing/power/GDS line, and
   update §5.2 / docs.pdf §7.3-7.4 text to mention cell padding 3 + per-layer adjustment (docs still say d0.40 + adj
   0.10 only, and table row E = global route only; add the DR story: pad 0 -> 668k/504k non-converging; pad 2 -> stalls
   ~140; pad 3 -> result).
2. Make the winning settings the defaults: in `config.mk` add `CELL_PAD_IN_SITES_GLOBAL_PLACEMENT ?= 3`,
   `CELL_PAD_IN_SITES_DETAIL_PLACEMENT ?= 3`, `ROUTING_LAYER_ADJUSTMENTS ?= met1:0.30 met2:0.20`, and make
   RESPREAD on by default in run_pnr_full.sh (or document `RESPREAD=1`). Note: respread.tcl reads the padding env var,
   which run_pnr_full.sh only gets if exported — export it from config defaults or the script.
3. If pnr22 also stalls at O(100): the leftover hotspot (pnr20) was ~200x120 um at x 2.0-2.16, y 1.08-1.20 mm: long
   broadcast nets (buf_16 / nand2_8 drivers, fanout 10-40, 300-730 um; probably ROM address fan-out to the 48 banks)
   crossing the bank-mux logic, plus 226 antenna diodes. Ideas: a placement blockage / lower max density there; a
   two-level bank mux (gen_chip.py banked_rom); or per-bank-group address buffering in the RTL.
4. Commit once the user agrees (nothing committed since a310943). Large files: `rtl/chip/sky130/out/1_synth.v` (24 MB,
   s98k netlist), `out/h366k/1_synth.v.gz`, `out/pnr/` (GDS etc.; check sizes first). Don't commit `rtl/chip/build/`.
### State of the docs
- `docs/make_docs_pdf.py`, `docs/MOS-CHIP.md`, `rtl/chip/README.md`, `rtl/chip/caravel/README.md` are updated for s98k +
  QAT + banked ROM (throughput 46.0k clk/token -> ~217 tok/s at 10 MHz; 3 SRAM macros). `docs.pdf` is an interim build
  (P&R table from the unfinished pnr17 variant). `docs/pnr_results.json` is interim too.
### Final-model artifacts (all verified)
- `experiments/nano/` = s98k QAT (tapeout); `experiments/nano/s98k_fp/` = float s98k; `experiments/nano/h366k/` = archived.
- `build/nano/` = s98k QAT image + `rtl/` (gen with 48-bank ROM, run/ from the 64-token --sram bit-exact sim).
- `rtl/chip/sky130/out/1_synth.v` = s98k QAT bank-8 netlist (same ROM source as build/nano/rtl/gen).

## 2026-12-15 11:04 — resumed
- pnr22 was killed after DR iter 4 (WSL restarted). Relaunched route→GDS from intact 5_2_fillcell.odb as **pnr23**
  (`~/eda/runs/pnr23_qb8_d040_pad3_route.log`, variant qb8_d040_pad3, SKIP_PREP=1, same settings).
- Made the pad-3 / per-layer settings defaults: config.mk (`CELL_PAD_IN_SITES_*=3`, `ROUTING_LAYER_ADJUSTMENTS=met1:0.30 met2:0.20`),
  run_pnr_full.sh now exports padding + RESPREAD_DENSITY and runs respread by default (`RESPREAD=` disables).
- Next: when pnr23 reaches GDS → collect_results (FLOW_VARIANT=qb8_d040_pad3), docs.pdf, MOS-CHIP.md PNR_FINAL, ask user to commit.
- pnr23 DR converged to **0 violations** (per-iteration: 228734/108268/103064/21660/7623/4706/3297/2388/1949/1003/225/147/100/21/7/6/6/6/5/3/0). Flow continues to 5_route/6_*/GDS.
- **pnr23 finished 12:26: GDS written** (`$FLOW_HOME/results/sky130hd/mos_nanoh/qb8_d040_pad3/6_final.gds`, copied to
  rtl/chip/sky130/out/pnr/, 366 MB, gitignored via out/pnr/.gitignore with def/spef/v). Setup +16.77 ns, hold +0.19 ns, 3.2 mW,
  DR wire 13.7 m. collect_results → docs/pnr_results.json (added antenna row); docs.pdf (18 pp, §7.3 runs E/F/G table,
  §9 new issue) and MOS-CHIP.md §5.2 (PNR_FINAL replaced) updated.
- **Open signoff items:** 8 antenna nets (ANT-0009: some need >10 diodes), 1,233 max-slew pins (~80 drivers, worst 2.37 ns
  vs 1.5) and 86 max-cap. Fix = post-route ECO (repair_antennas / repair_design + incremental detailed_route), or leave to
  LibreLane re-hardening. NOTE: never edit run_pnr_full.sh while it runs (bash reads it incrementally → "line 25" error).
- Nothing committed yet — ask the user.

## 2026-12-15 afternoon — committed c7f637c, post-route ECO
- User agreed: committed everything as **c7f637c** (not pushed). rtl/chip/build/ now in .gitignore.
- Slew/cap cause: 86 x4 drivers on ~0.7-0.95 mm, fanout ~20 nets (ROM bank-select / address broadcast). Placement/GRT
  estimates of wire cap are 2.5-3x below RCX (coupling in the dense ROM) so the flow's repair_design missed them.
- New `rtl/chip/sky130/post_route_eco.tcl` + `eco.mk` (runs a tcl inside the ORFS make env):
  ECO_PHASE=place: targets = nets of RCX violators (176), dont_touch all others, wire cap x3 (ECO_WIRE_CAP_SCALE),
  repair_design → 228 buffers/175 nets, 24 resizes; DPL; incremental GRT; repair_antennas -ratio_margin 30 (2 diodes,
  after renaming flow diodes ANTENNA_* → GRT_ANTENNA_* to avoid ODB-0385); fillers → 7_1_eco_place.odb.
  Gotchas: repair_design on read_spef alone falls back to wire-load models and resizes 21k cells (don't);
  remove_fillers must precede global_route -start_incremental (else GRT segfault); global_route drops all
  detailed wires → ECO_PHASE=route is a full DR (~75 min) → 7_2_eco_route.odb + RCX checks.
- Log: ~/eda/runs/eco/eco_route.log. If clean: copy 7_2_eco_route.odb over 5_3_route.odb (back up first) and run
  STEPS="5_route 5_route.sdc 6_1_fill 6_1_fill.sdc 6_final.sdc 6_report gds" SKIP_PREP=1 FLOW_VARIANT=qb8_d040_pad3 run_pnr_full.sh,
  then collect_results + docs.
- ECO round 1 (7_2_eco1_route.odb/.spef, eco1_route.log): DR 230,381 → 0 (21 iter). RCX: slew 1233→254 pins (23 drivers,
  worst 1.88 ns), cap 86→25, setup +16.83, hold +0.22. BUT post-DR check_antennas: 663 nets / 775 pins.
- **Docs error to fix:** ORFS only checks antennas on GLOBAL routes (antenna.log from 5_1_grt). Post-DR check of the
  committed GDS (6_final.odb): **430 nets / 487 pins** (reports/.../6_final_antenna_dr.log), not "8 nets" as docs/c7f637c say.
- ECO round 2 (running, log ~/eda/runs/eco/eco_route.log): place from eco1 + 775 diodes (one per flagged pin, eco2_DIODE_n)
  + 63 buffers/100 nets; then full route. If antennas still >0, iterate (each round ~95 min).
- ECO round 2 result (7_2_eco_route.odb/.spef; DR kept the eco1 wires, 11,794 → 0 in 4 iterations): RCX slew 45 pins,
  cap 1, setup +23.02, hold +0.18. Antenna: 677 nets / 790 pins — diodes did NOT help: all 775 eco2 diodes are connected,
  but DRT routes the diode pin up through met3, so check_antennas sees the diode only on met3 (required 3194) and not on
  the met1/met2 segment where the gate violates (required stays 400). Diodes only protect layers they are wired at/below.
  Layer mix (eco1): met1 230, met2 86, met3 446, met4 22. Original GDS post-DR: 430 nets.
- Options: leave antenna to LibreLane hardening; or GRT-stage repair_antennas with a large -ratio_margin (more diodes,
  routed in the net's tree); or DRT/jumper support in a newer OpenROAD. Asked the user.
- **User chose option 1 (16:15):** round-2 ECO layout is final; antennas left to LibreLane. Original routed db backed up
  as results/.../5_3_route.pre_eco.odb; 7_2_eco_route.odb copied to 5_3_route.odb; pnr24 regenerated 5_route..GDS
  (~/eda/runs/pnr24_eco_final.log). Final: 0 DRC, setup +23.02 / hold +0.18 ns, slew/cap/fanout 45/1/0, 2.9 mW,
  2.97 mm² placed (30%), antenna (routed) 677 nets / 790 pins.
- Flow now: antenna_dr.tcl as POST_DETAIL_ROUTE_TCL (5_3_antenna_dr.rpt) and run after gds by run_pnr_full.sh
  (6_antenna_dr.rpt); collect_results prefers it; also fixed "nan" final area (Design area is in 6_report.log).
- Docs corrected (docs.pdf 19 pp: summary bullet, §7.3 post-route repair + antennas paragraphs, §9 issue #4 High
  antenna, Low slew; MOS-CHIP §5.2). Not committed yet — ask user.

## 2026-12-17/18 — registered SRAM read data: 10 → 25 MHz (docs issue "Speed")
State at start: everything up to 70ec804 committed, nothing running. Picked the top actionable open issue.
- **RTL:** `mos_chip` `VM_SRAM` is now an int: 0 flop, 1 the 2-clock step of the first layout, **2 = 3-clock step
  (A, B, C) with the SRAM read data registered at the end of B** (`mos_vmem_sram` `RDREG`, ports `pa`/`pb`).
  Logic fed by read data gets a full clock (C) instead of half (OpenRAM drives dout after the falling edge).
  `mos_caravel_core` has a `VM_SRAM` parameter, default 2.
- **Bug found by the 3-clock sim (a host-interface race, also latent in VM_SRAM=1):** `busy` only rose at the next
  gclk edge, so a host polling busy right after a 1-clk seq_reset/start pulse saw "idle", sent the next command,
  and the start was dropped (sim hung). Fix: `busy = (q != Q_IDLE) | pend` (pend = held start/reset).
- **Verified:** sim_chip flop 16 tok, `--sram2` (VM_SRAM=1) 16 tok, `--sram` (VM_SRAM=2) 64 tok all BIT-EXACT;
  `--sram` mean **68,984 clk/token**; `caravel/run_tb_caravel.sh` 64/64. (`--sram` now means VM_SRAM=2.)
- **SDC:** `constraint.sdc` rewritten for the 3-clock step (gclk edges {1 2 7}, multicycle 3/2 to the write port),
  period from `$CLK_PERIOD_NS` (default 40 = 25 MHz). Old one kept as `constraint_vm2.sdc`.
- **Synthesis** (scratch, then copied to `out/`): 1.1975 mm², same as before.
- **P&R variant `vm3_40`** (logs `~/eda/runs/pnr25_vm3_40.log` to CTS, `pnr26_vm3_40_route.log` route→GDS):
  placement worst slack +3.48 ns @40 ns (critical: read register → vec LUT → SRAM din0, 35 ns ⇒ f_max ≈ 28 MHz);
  CTS +2.50 ns, TNS 0. → ~362 tok/s at 25 MHz (was ~217 at 10 MHz).
- **Power numbers were wrong:** OpenSTA default activity gives ~0 logic activity on the old layout (2.9 mW, the
  docs number) and ~0.5 W on the new one (activity explodes through the ROM XOR logic). New `sky130/power.tcl`
  sets uniform activity 5/10/20%: old layout @10 MHz 5.0 / 7.1 / 11.3 mW; collect_results now uses it.
- Docs (make_docs_pdf.py: data, summary, §4 + new Figure 2, §6, §7.2, §8, §9 issues; rtl/chip/README.md) updated;
  final layout numbers come from collect_results.
- **Result (2026-12-18, variant `vm3_40`):** DR 230,428 → … → 15 → 14 → **0** (23 iter). The container restart killed
  6_report; resumed with `SKIP_PREP=1 FLOW_VARIANT=vm3_40 CLK_PERIOD_NS=40 STEPS="6_report gds" ./run_pnr_full.sh`
  (log `~/eda/runs/pnr27_vm3_40_report.log`). **Final at 25 MHz, extracted: setup +4.14 ns, TNS 0, hold +0.20 ns**;
  slew/cap/fanout 1,209 / 51 / 0 (no post-route ECO run on this layout); antenna (routed) 452 nets / 491 pins;
  power 12.9 / 19.1 / 31.6 mW at 5/10/20% activity; 2.97 mm² placed (30%). GDS in results/.../vm3_40/ and copied to
  `rtl/chip/sky130/out/pnr/` (gitignored). `out/1_synth.v` re-synthesized = byte-identical to the routed netlist.
- collect_results (FLOW_VARIANT=vm3_40) → docs/pnr_results.json; docs.pdf rebuilt (19 pp; §7.3 run H paragraph,
  §9: slew now Medium, antenna 452); MOS-CHIP.md §5.3 added. Old run-G ECO logs (7_eco*) in out/pnr are run G's.
- Committed (not pushed).
### Next options
1. post_route_eco.tcl rounds on vm3_40 (slew 1,209 → ~45 expected; ~95 min/round). Keep the result only if setup stays ≥ 0 at 40 ns.
2. Pipeline the vec LUT (f_max is now set by read-register → LUT ROM → write port, ~35 ns).
3. Gate-level sim with SDF; activity-based power (VCD/SAIF) instead of uniform activity.
4. LibreLane/caravel_user_project packaging (needs network + their toolchain): antennas, DRC/LVS precheck.

## MASTER TODO LIST (2026-12-19) — everything still open
Status: [ ] open · [~] in progress · [x] done · [ext] needs money / accounts / hardware / a foundry: cannot be done here.
Order = the order to work through them (tapeout-blocking first, long jobs started early so they run in parallel).

### A. SKY130 / Caravel tapeout readiness (tapeout candidate = ps40_v2: ORFS variant `ps40` + antenna/hold/pin ECO, 25 MHz)
- [x] A1. Put the local ORFS patch (report_metrics.tcl, SKIP_CLOCK_SKEW_REPORT) in the repo so the flow is reproducible.
- [x] A2. Post-route slew/cap repair on vm3_40 (`post_route_eco.tcl`, 1–2 rounds): 1,209 slew / 51 cap pins → ~0.
      Keep only if 0 DRC and setup ≥ 0 at 40 ns. Then regenerate 5_route..GDS, collect_results.
- [x] A3. Fetch the open SKY130 PDK pieces missing here: sky130_fd_sc_hd Verilog cell models and the SS/FF corner libs.
- [x] A4. Gate-level simulation of the routed netlist (6_final.v) on the sim_chip vectors: tokens must match the golden.
- [x] A5. Activity-based power from the gate-level sim (VCD/SAIF) instead of the uniform 5/10/20% assumption.
      ps40_v2: 8.26 mW at 25 MHz TT (1 token, mean activity 2.18%/clock) vs 19 mW at uniform 10%.
- [x] A6. Multi-corner STA of the final layout (SS 100C 1.60V, FF -40C 1.95V; SRAM lib exists for TT only → note).
- [x] A7. Antennas (452 nets on routed wires): try GRT-stage diode repair with margin before detailed routing; else leave to
      LibreLane and say so.
- [ext] A8. LibreLane hardening + caravel_user_project wrapper + `make precheck` (DRC/LVS/XOR). Blocked here: both run
      in Docker, and Docker Desktop's WSL integration is off (user setting); this OpenROAD is too old for LibreLane 3.
      Done instead: Magic DRC + Netgen LVS + short check (signoff.sh) on the macro.
- [ext] A9. Shuttle submission (ChipFoundry account, ~$15k), fabrication, packaged parts.

### B. Using the chip (host side)
- [x] B1. Caravel management-core firmware (C) for the Wishbone interface: prompt in over UART, generated text out.
- [x] B2. Host tool (Python): talk to the chip (UART via Caravel, or GPIO via a bridge MCU), encode/decode the 64-char
      vocab; plus a simulation backend so it can be run today against the RTL/golden model.
- [x] B3. USB-C bridge (the user's eGPU-style idea, scoped to this chip): RP2040 firmware that exposes USB CDC to the
      host and drives the chip's GPIO mode (io[8..25]); wiring table. Compile-check if a toolchain installs.
- [ext] B4. Bring-up board (PCB), lab test of real silicon.

### C. Chip improvements (each changes the RTL → re-verify, re-synth, re-layout; only after A is settled)
- [x] C1. Sampling unit (Gumbel-max + LFSR temperature sampling): golden (isa.py) + RTL + bit-exact check.
- [x] C2. Pipeline the longest unit paths (`mos_chip` PIPE = 1): RTL done + bit-exact; f_max gain to be measured by a
      synthesis + layout with PIPE = 1.

### D. Models and research
- [x] D1. Longer / better QAT for s98k (chip loss 0.790 vs 0.624 for the archived h366k). Done: s98k_qat1024 is better
      everywhere (chip 0.753, long-context 0.794); NOT in the layout (weights are hardwired: needs re-synth + re-route).
- [x] D2. Compaction research (stage 1, ARCH.md §6): implement and test the summarize and hybrid policies + pinning on CPU (Qwen 0.5B).
      Done (0.5B + 1.5B); hybrid = summarize at best; model size is what helps. Pinning by the model left for a GPU machine.
- [ext] D3. Compaction Engine RTL (slot table, pin bits, policy microcode) on the toy model (stage 3). Deferred: D2 found no
      policy for hardware to accelerate (attention-scored selection doesn't help); needs 3-7B tests on a GPU first.
- [ext] D4. Nemotron benchmark on the integer golden (needs a GPU machine; ~1 min/token on CPU).
- [ext] D5. FPGA prototype of MOS-C (needs an FPGA board), stage 4.
- [ext] D6. 2 nm / production chips (foundry partner, NDA PDK, $30M+).

### E. Housekeeping
- [x] E1. Top-level README: current state (s98k chip, 25 MHz, rtl/chip, docs.pdf) and pointers.
- [x] E2. Remove PLAN.md (not updated since Dec 13; ARCH.md + this file cover it). References repointed to ARCH.md.
- [x] E3. Docs on the ps40_v2 layout: docs.pdf (74,000 clk/token, corners, measured power), MOS-CHIP.md §5.4,
      out/ synthesis + out/pnr reports from ps40 (stale vm3_40 ECO reports removed).

### Progress on the list (2026-12-19)
- A1 done: `rtl/chip/sky130/orfs_patches/` (patch + orfs-env.sh.example).
- A2 running: `run_eco.sh` (2 rounds + swap + regenerate). First try failed in the route phase with 103 DRT-1010
  "non-orthogonal wire" errors on nets the repair buffered (leftover split wires); post_route_eco.tcl now destroys all
  signal wires before its full re-route. Resumed with RESUME_ROUTE=1. Log `~/eda/runs/eco_vm3_40b.log`.
- A3 done: PDK via ciel (`~/eda/ciel-venv`, PDK_ROOT=~/eda/pdk, sky130A 354ca965): cell Verilog models, all SS/FF/TT
  libs. The OpenRAM macro still has only a TT lib.
- A4: `rtl/chip/sky130/gls/run_gls.sh` (iverilog, official cell models + PDK SRAM model, tb_caravel). Pre-ECO routed
  netlist: 1/1 token matches (18.6 min). tb_caravel: `$urandom(expr)` made portable; `+VCD` dumps the netlist nets.
  Re-run on the post-ECO netlist with more tokens.
- A5 running: 1-token GLS with VCD on the pre-ECO layout (copied to `~/eda/runs/gls_pre_eco/` with odb/sdc/spef).
- B1-B3 done (host/README.md): protocol, host tool, fake device; RP2040 bridge firmware builds (xPack arm gcc 15.2 in
  `~/eda/toolchains`, pico-sdk in `~/eda/ext/pico-sdk`, cmake from pip); Caravel firmware compiles (xPack riscv gcc,
  caravel_mgmt_soc_litex headers in `~/eda/ext`); `rtl/chip/caravel/user_defines.v` pad defaults (constants checked
  against upstream: USER_STD_INPUT_PULLDOWN is 0x0c00). **Co-simulation host ⇄ RP2040 firmware ⇄ chip RTL:
  byte-identical to golden.**
- A6 (pre-ECO layout, `rtl/chip/sky130/corners.tcl`, SRAM TT lib in every corner): setup WS SS 100C 1.60V -28.73 ns,
  TT +4.14, FF -40C 1.95V +17.19; hold +0.49 / +0.16 / +0.04. f_max ~14.5 MHz (SS), ~28 (TT), ~44 (FF). The RP2040
  bridge default is 12.5 MHz (CHIP_CLOCK_DIV 10), which works on every corner. Re-run on the post-ECO layout.
- E1 done: top-level README rewritten.
- **C1 done (sampling)**. Gumbel-max: score_i = logit_i + rshr(G[lfsr >> 8] * tq, f11), tq = T * 16 (0 = greedy,
  bit-identical to the old argmax). G = 256-entry LROM table of -ln(-ln((u+0.5)/256)) in logit codes (`isa.add_sampler(img)`
  appends it and sets ARGMAX f9 = LUT id, f11 = shift; image meta "sampler"). 16-bit Fibonacci LFSR (taps 16,14,13,11),
  8 steps per vocab element, reset to 0xACE1 by rst_n and the sequence reset (same prompt + T -> same text). No extra
  cycles. RTL: `mos_vec` SAMPLE param (from gen `mos_chip_cfg.svh` SAMPLE = image has sampler), `mos_chip` input
  `temp[7:0]`; Caravel core: Wishbone 0x10 RW TEMP, GPIO io[29:26] = tq / 4 (pulled down = greedy); all of it absent
  when SAMPLE = 0, so the routed layout (no sampler) is unchanged in function — **re-synthesis identity still to be
  checked once the ECO run frees RAM**. Protocol `'T' tq -> 'K'` in host/PROTOCOL.md, mos_host.py (`-t T`, `--sampler`
  for golden), fake_device.py, RP2040 bridge (GP17..20 -> io26..29), Caravel firmware (MOS[4]).
  Verified: sim_chip `--sampler --temp 16` flop 24 tokens BIT-EXACT; `--sram --sampler --temp 24` 16 tokens BIT-EXACT;
  run_tb_caravel TEMP=24 16/16 (Wishbone + GPIO); greedy regressions 16/16; co-sim host ⇄ RP2040 fw ⇄ chip RTL at
  T = 1.5: byte-identical to golden. Both firmwares rebuild. Text at T = 0.5 stays fluent; T >= 1 is noisy (98k model).
  To put it on silicon: build the image with add_sampler, regenerate gen/, re-synthesize and re-run the layout.
- **C2 RTL done (PIPE = 1), not yet laid out.** The routed layout's worst paths (corners.tcl, instances mapped back to
  net names through 6_final.v) are not the vec LUT path the docs named: (1) NORM output: SRAM read reg -> v*r -> rshr ->
  t_c * gamma (25x24) -> rshr -> sat -> SRAM din, 67 ns at SS (v*r+rshr 29, *gamma 21, rest 17); (2) a LROM path
  into the router: read reg -> vec LUT address -> LROM (15 ns) -> router interpolation (dl, dl_r) -> score add -> chr,
  71 ns at SS; it is functionally false for s98k (int8: interpolation never used) but timed. Same two endpoints are
  the worst at TT (slack 4.1 / 5.4 ns) and FF. PIPE = 1: NORM in 3 steps (registers t_c, t_c*G + SH), vec LUT output
  registered before the write (S_LUTW), router LROM output registered before the add (S_SCA; interpolation S_SC2 ->
  S_SC3 -> S_SCA), sampled ARGMAX registered (S_ARG2), interpolated-LUT logic in vec + router removed unless the image
  is act16 (XW = 16). Cost: +7.8% clocks/token (22,299 vs 20,691 flop; 64,739 SRAM mode with sampler).
  Verified bit-exact: flop 24 tokens; SRAM + PIPE + sampler T = 1.25 16 tokens; act16 interp image nano_a16r with PIPE
  + sampler 6 tokens; PIPE = 0 regressions (SRAM 16, nano_a16r 4, Caravel core 16/16). Expected: the next-longest paths
  (unknown; get them with report_checks -group_path_count after the ECO) set the new f_max. `sim_chip.py --pipe`;
  Caravel core parameter PIPE (default 0 = the routed layout).
- A8: no Docker in WSL (Docker Desktop not integrated), so no cf-precheck container. Installed magic 8.3.465,
  netgen 1.5.272, klayout 0.30.14 in micromamba env `signoff` (MAMBA_ROOT_PREFIX=~/eda/mamba); LibreLane 3.0.19 is on
  PyPI. Plan: magic DRC + netgen LVS + KLayout DRC on the post-ECO GDS.
- D3 (first step, negative result): pinned KV "sink" slots (StreamingLLM style; the simplest Compaction Engine
  policy for the s98k chip's 32-slot NoPE ring). Golden option `img.meta["kv_sinks"]` (isa.Chip._attn; gen_chip
  refuses it, no RTL). `experiments/nano/kv_sinks.py`, 8 x 1024-char val segments, chip loss: S=0 0.810, 1 0.816,
  2 0.822, 4 0.834 (S=8 in results_kv_sinks.json) -> worse in every position bucket; no sink hardware. Same lesson as
  the Qwen runs: dropping recent context for fixed old context does not pay. **Found instead:** loss rises with
  position even without sinks (0.59 at chars 32-128, 0.78 at 128-512, 0.85 at 512-1024): training uses 128-char
  segments (with the chip's 32-slot attention mask), so past 128 chars the Mamba states are out of distribution.
  -> D1: continue QAT on longer sequences (--seq 512).
- D1 follow-up (mixed result, tapeout model unchanged): 55 min QAT from s98k at --seq 512 (batch 8, lr 5e-4,
  out experiments/nano/s98k_qat512, image build/nano_q512). Standard eval (2048 chars, 128-char segs): chip loss
  0.770 vs 0.790 (fp 0.736, top-1 agree 88.5%). Long context (kv_sinks.py --chars 1024 --segs 8 --sinks 0,
  results_kv_q512.json): 0.828 vs 0.810; by position 0.568 vs 0.594 (32-128), 0.793 vs 0.779 (128-512),
  0.882 vs 0.849 (512-1024). So longer training sequences help mid-range but not the long tail; the 128-512 /
  512+ rise is not just Mamba-state distribution shift. Not swapped in (would need re-synthesis and re-route for
  a 2.5% short-context gain). Next options: longer run with --seq 1024 and lower LR, or a state-decay
  regulariser; low priority versus tapeout tasks.
- D2 (summarize done; hybrid not run): summarize policy on Qwen2.5-0.5B, L = 2k/4k, budget 512/1024, needle at
  10/50/90% depth (experiments/compaction_summarize.py, results_compaction_summarize.jsonl): 3/12 found, all at 90%
  depth (2k: both budgets; 4k: B=1024 only); 0/8 at 10% and 50%. The "summary" never contains the key (the 0.5B
  model copies recent notes). Matches the eviction results: summarize needs a stronger model (>= 1.5B) to be worth
  hardware; the hybrid policy is deferred until a >= 1.5B run is affordable (CPU-only, ~10 min per 4k trial at 0.5B).
- A2 (in progress): ECO round 1 (vm3_40, 40 ns): max slew 1,209 → 388, max cap 51 → 25, 0 DRC, TT setup +4.41 /
  hold +0.16 ns; antennas got worse (452 → 640 nets / 734 pins: new buffers + re-routed wires) → A7 still needed.
  The machine rebooted during round 2's detailed route (round 2 place had finished: 7_1_eco_place.odb 04:52).
  run_eco.sh gained START_ROUND (continue from 7_2_eco$((k-1))_route); resumed 2026-12-19 10:51 with
  `FLOW_VARIANT=vm3_40 START_ROUND=2 ROUNDS=2 RESUME_ROUTE=1 setsid nohup ./run_eco.sh` → ~/eda/runs/eco_vm3_40c.log.
- C1/C2 synthesis bug found and fixed: Yosys could not parse mos_vec.sv (`return` in function lfsr8; Verilator had
  accepted it), and the committed build/nano/rtl/gen/mos_chip_cfg.svh predated the SAMPLE localparam (regenerated:
  ROM identical, cfg gains SAMPLE = 0). Both PIPE values and a SAMPLE = 1 image now elaborate in Yosys; SRAM
  16-token runs (baseline, and sampler + PIPE at temp 24) still BIT-EXACT. Lesson: run a Yosys elaboration after
  every RTL change, not only Verilator.
- C2 measurement step 1: synth.sh gained PIPE=1 (hierarchy -chparam); new synth_sta.tcl = wire-free SS STA of a
  netlist, to compare PIPE 0/1 logic depth before spending a ~6 h layout on PIPE = 1.
- C2 measured before layout (wire-free SS 100C 1.60V, after repair_design fanout buffering; synth_sta.tcl +
  new sta_modes.py). Plain STA is misleading here: it times arcs between units that never run together (vec's
  vm_rdata-driven LUT address → shared LUT ROM → SSM table registers showed up as an "SSM −13 ns" path). sta_modes.py
  holds the microcode opcode (u_chip.op) constant per instruction (set_case_analysis) and keeps only the active
  unit's endpoints. Result, worst real path per build (needed period at 40 ns budget):
  PIPE=0: ROUTER u_rt.chr 61.5 ns (NORM → SRAM din 53.8, SSM accy 46.0) → 16.3 MHz.
  PIPE=1: SSM u_ssm.accy 45.5 ns (NORM/LUT/ARGMAX → SRAM din 44.4; router now meets) → 22.0 MHz.
  = +35% clock vs +7.8% cycles/token against the layout's own netlist (out/1_synth.v, 1.1975 mm²). Fair baseline
  (PIPE=0 re-synthesized from today's RTL, ~/eda/runs/synth_pipe0, 1.2044 mm²): ROUTER u_rt.chr 55.0 ns, NORM → din
  53.2, SSM accy 45.5 → 18.2 MHz (the router path varies ~6 ns between syntheses). So PIPE=1 (1.1899 mm²): +21%
  clock, ~+12% tok/s at SS (wire-free; routed adds ~15-30% to these paths).
  Next limiter if more is wanted: the SSM inner loop (s·dA + term → sat → s2·cr → accy) and the NORM output → din.
- Tapeout candidate = PIPE=1 + sampler (build/nano_s = build/nano image + isa.add_sampler; gen RTL in
  build/nano_s/rtl/gen, LROM +256 words). Verified: sim_chip --sram --sampler --temp 24 --pipe 16 tok BIT-EXACT;
  Caravel core with PIPE=1 (run_tb_caravel.sh gained PIPE=) TEMP=24 16/16. Synthesis → ~/eda/runs/synth_pipe1_s;
  layout variant `ps40` (40 ns) chained to start after the ECO (~/eda/runs/chain_ps40.sh → pnr28_ps40.log).
- Sampler build regressed timing (mode STA, PIPE=1+SAMPLE=1 first netlist: 58.0 ns, 17.2 MHz vs 45.5 without the
  sampler). Two RTL causes, both fixed in mos_vec.sv (bit-exact: SRAM/flop × sampler/PIPE 16-tok runs, Caravel
  PIPE=1 TEMP=24 16/16):
  1. the interpolated-LUT datapath (dl multiply → lint → VMEM wdata) survived although INTERP = 0: with SAMPLE = 1
     the state register is also compared in g_samp, so Yosys no longer extracts the FSM and cannot prove S_LUT2
     unreachable. lint is now constant 0 when INTERP = 0.
  2. noise path LUT ROM → G·tq multiply → nzq inside cycle C (structurally reachable from the vm_rdata-driven LUT
     address). PIPE now registers the raw table word (gq) in S_ARG and multiplies in S_ARG2 (3 periods).
  The chained ps40 layout was stopped before it started; re-synthesis → ~/eda/runs/synth_pipe1_s (old netlist kept
  as synth_pipe1_s_old).
  Fixed netlist (1.1946 mm²): mode STA limit SSM u_ssm.accy 46.1 ns → 21.7 MHz (NORM → din gone; tok_out/sbest
  −0.78 at 40 ns). ps40 chain re-armed (PID 7741) on it.
- A2 DONE (2026-12-19 13:13, ~/eda/runs/eco_vm3_40c.log): ECO round 2 → max slew 169 (round 1 388, before 1,209),
  max cap 8 (25, 51), 0 DRC, TT setup +4.42 / hold +0.13 ns; antennas 680 nets / 764 pins (worse: ECO buffers + longer
  re-routes; A7 via the GRT margin patch in ps40). collect_results run (docs/pnr_results.json, out/pnr/).
- A6 on the post-ECO layout (corners.tcl, ~/eda/runs/corners_vm3_40_eco.log): SS −28.02 / +0.45 (f_max 14.7 MHz),
  TT +4.42 / +0.13 (28.1), FF +17.50 / +0.02 (44.4).
- A8 blocked here: the signoff env's magic 8.3.465 is too old for the installed PDK tech file (needs ≥ 8.3.693;
  the batch run "passed" with 0 errors only because nothing loaded — ignore it); newest packaged magic is 8.3.678;
  the conda KLayout 0.30.14 has no Ruby, so sky130A_mr.drc cannot run. Needs a magic built from source (or a
  matching older PDK), or KLayout with Ruby. Building magic from source here needs the user's permission.
- A4 DONE on the post-ECO netlist (~/eda/runs/gls_post_eco): GLS 4/4 tokens match the golden-checked RTL run
  (72 min, 9.2 GB). The 1-token +VCD rerun hit the 2 h background limit (VCD deleted). A5 will use the complete
  pre-ECO VCD with the pre-ECO odb/spef (~/eda/runs/gls_pre_eco; same logic, the ECO only adds buffers) once ps40's
  routing has freed memory (power_vcd.tcl reads the 2.3 GB VCD).
- ps40 (PIPE=1 + sampler, GRT antenna margin 20 / 8 iters): GRT antenna repair inserted 302 diodes → 12 nets /
  14 pins left after global routing (vs 452+ after detailed routing on vm3_40); detailed route started 13:55.
- A5 attempt (power_vcd.tcl on ~/eda/runs/gls_pre_eco, 384 s, 26 GB peak): NOT usable. Only clock nets and the
  SRAM macros got activity; sequential/combinational switching = 0 exactly, although the VCD scope tb_caravel/dut
  holds plain net names (net4919 …) as well as escaped ones (\u_chip.ca_conv[0]). So read_power_activities matched
  (almost) nothing. Next: report_activity_annotation to count annotated pins; try a SAIF (iverilog can't write
  one; convert the VCD with vcd2saif) or a VCD restricted to the dut scope with $dumpvars(0, dut). Docs keep the
  uniform-activity estimate.
- ps40 DONE (19:21; ~/eda/runs/pnr28_ps40.log, corners_ps40.log): 0 DRC (22 DR iterations), corners SS −16.29 /
  +0.40 (f_max 17.8 MHz), TT +10.94 / +0.14 (34.4), FF +18.37 / +0.03 (46.3); finish report: max slew 1,429 / max
  cap 60 (needs the same 2-round ECO as vm3_40), antennas after detailed routing 414 nets / 465 pins: the GRT 20%
  margin (302 diodes, 12 nets left after global routing) did NOT survive detailed routing (vm3_40 pre-ECO: 452).
  Cycles/token (PIPE=1 + sampler, 64-token mean, SRAM, bit-exact at temp 24 and 0): 74,000 (+7.3% vs 68,984).
  tok/s at each corner's f_max: SS 240 (vm3_40 213), TT 465 (407), FF 626 (644); at a fixed 25 MHz 338 (362).
  Worth it with a faster clock: RP2040 125 MHz / 8 = 15.625 MHz meets SS → 211 tok/s everywhere (now 181 at 12.5).
  → ps40 is the better tapeout candidate (and has the sampler); needs ECO + antenna fix + its own GLS.
- ps40 ECO DONE (2 rounds, 23:34; ~/eda/runs/eco_ps40.log): max slew 1,429 → 149, max cap 60 → 15, 0 DRC; corners
  (corners_ps40_eco.log) SS −16.09 / +0.40 (17.9 MHz), TT +10.94 / +0.07, FF +18.41 / **−0.02 hold**: one endpoint,
  u_chip.tok[3] (gclk register fed from the clk-domain token input; clk/gclk tree skew), next worst +0.02. Fix: a
  hold-repair pass at the FF corner (repair_timing -hold with the ff lib, margin ~0.1 ns) + incremental route; the
  ECO script only repairs slew/cap at TT. Antennas 414 → 639 nets (same pattern as vm3_40).
- A8: magic 8.3.715 built from source (--with-opengl=no) in ~/eda/magic-new (needed: PDK tech requires ≥ 8.3.693).
  Full-chip DRC of the post-ECO vm3_40 GDS running detached (~/eda/runs/drc_vm3_40/run_magic_drc.sh, magic.log,
  drc_magic.rpt); GDS read warns "Unknown layer/datatype 14/0" in mos_caravel_core (check what ORFS writes there).
- post_route_eco.tcl gained ECO_HOLD_MARGIN (repair_timing -hold at TT with margin, in the place phase). ps40 round 3
  (ECO_HOLD_MARGIN=0.15, START_ROUND=3) chained after the magic DRC (~/eda/runs/chain_eco3_ps40.sh →
  eco_ps40_r3.log); afterwards: corners.tcl (FF hold must be ≥ 0), GLS of the ps40 netlist, magic DRC + LVS of ps40.
- A8 magic DRC, first full run (vm3_40 post-ECO GDS, drc(full), 7,805 s, 11.5 GB): 16,733,264 errors, all device-
  level rules (diff/tap, licon, li, poly, "SRAM core"). One OpenRAM sky130_sram_2kbyte macro alone (PDK GDS) gives
  5,579,161 → the 3 macros are essentially the whole count: their bit-cell arrays rely on foundry SRAM rule
  exceptions (precheck excludes them: KLayout sram_exclude). Rerun with the SRAM as LEF abstract (lef read +
  gds noduplicates) on both layouts: ~/eda/runs/drc2_{vm3_40,ps40}/ (run.sh, drc.tcl, drc_magic.rpt).
- ps40 ECO round 3 (ECO_HOLD_MARGIN=0.15; eco_ps40_r3.log, corners_ps40_eco3.log): repair_timing found no hold
  violations at TT with the placement-estimated parasitics (so the margin did nothing); after re-route FF hold is
  +0.01 ns (met, marginal: by routing change, not by repair), TT +0.11, SS +0.40; setup SS −16.09, TT +10.97,
  FF +18.33; max slew 135 / max cap 9; antennas 645 nets. For real hold margin the repair needs the FF library
  (multi-corner: define_corners before load) or RCX parasitics in the place phase.
- A7 post-DRT antenna loop (new antenna_post_drt.tcl: check_antennas → repair_antennas → incremental
  detailed_route): fails in this OpenROAD (2.0-12381) with GRT-0221 "Cannot create wire for net _000001_" right at
  the first repair_antennas, with and without read_guides (7_eco_route.guide). repair_antennas here only works on
  live global routes. Kept the script (newer OpenROAD supports this); for this layout the options are LibreLane's
  flow (antenna repair after DRT + its own diode insertion) or a full re-run of 5_1_grt..5_3_route with more GRT
  margin plus our post-route ECO diodes (ECO_ANT, which "did not help" on the first layout).
- A8 magic DRC with SRAM as LEF abstracts (~/eda/runs/drc2_*, ~6,550 s, 3.5 GB): vm3_40 5,825 (licon.8a 5,708,
  met5.2 53, subcell overlap 38, misc 21), ps40 5,937 (licon.8a 5,819, met5.2 88, met3.2 14, via 14, misc 2). No
  standard cell has licon.8a on its own (all 428 hd cells checked one by one: only the expected tap/latch-up
  errors of an isolated cell) → licon.8a comes from cell abutment / placement; window run in ~/eda/runs/drc_win.
- A4 for the tapeout candidate: GLS of the ps40 post-ECO (round 3) netlist with the sampler at TEMP=24: 3/3 tokens
  match the golden-checked RTL run (1,935 s, 9.2 GB; ~/eda/runs/gls_ps40).
- licon.8a not localised yet: the windowed magic DRC (~/eda/runs/drc_win, `box 1500um ...` + drc check) ran > 50 min
  like a full-chip check and was stopped. Next: full run that writes the boxes (drc listall why → coordinates) and
  map them to DEF instances; or KLayout with Ruby (conda build lacks it) for a second opinion.
- **A8 LVS (ps40 round 3) found a real VDD-VSS short, in BOTH post-ECO layouts, incl. the vm3_40 documented in
  docs.pdf / commit 9ee1b1d.** Magic extracts VPWR = VGND = one net; a KLayout trace of li1..met5 on the ps40 GDS
  agrees, and deleting the 6 probe cells separates them again. Cause: post_route_eco.tcl ran repair_design without
  `set_dont_use $DONT_USE_CELLS`, so it inserted probe_p_8 / probec_p_8 buffers, whose met4/met5 probe pads (VPWR,
  VGND, X) land on the straps. The pre-ECO layouts have none. Router DRC, STA and GLS do not see this.
  Fix: DONT_USE in the ECO, ECO_SWAP_PROBE=1 (probe → buf_8 in place, then full re-route), the route phase refuses
  probe cells. Re-routes: ~/eda/runs/chain_probefix.sh (ps40 round 4, then vm3_40 round 3; chain_probefix.log).
  New check: rtl/chip/sky130/check_pg_short.py <gds> <def>; run after every route.
  After it: redo corners, GLS, magic DRC and LVS (the post-ECO numbers above belong to the shorted netlists).
- LVS setup: the netlist must be powered (OpenROAD `write_verilog -include_pwr_gnd`, ~/eda/runs/lvs_ps40/pwr.tcl);
  the first netgen run used the unpowered 6_final.v, hence 951,717 vs 191,866 nets. Instance counts match for every
  cell type (195,967). No LVS pass yet.
- VDD/VSS have no top-level pins (0 bterms): Caravel integration needs vccd1/vssd1 pins on the macro (A8 wrapper).
- The 14:27 magic DRC box run and the netgen run died with a WSL restart, not from a tool error; rerun both.
- Sign-off chain queued behind the re-routes: ~/eda/runs/chain_signoff.sh → chain_signoff.log, per layout ~/eda/runs/so_{ps40,vm3_40}/ (metal VDD/VSS check, corners, powered LVS, magic DRC with boxes, GLS for ps40).
- Confirmed on vm3_40 too (KLayout trace of its post-ECO GDS: VDD and VSS one net; separate without the 6 probe cells). check_pg_short.py self-test on the shorted ps40 GDS: FAIL, exit 1, as it should; a pass on a good layout is still to be seen (sign-off chain).
- **ps40 round 4 (probe cells → buf_8, 00:59 Dec 21): short fixed.** check_pg_short.py on the new GDS: OK, VDD and VSS on
  separate nets; 0 probe cells, 0 router DRC. Corners (corners_ps40_eco4.log): SS −16.12 / +0.40 (f_max 17.8 MHz),
  TT +10.96 / +0.13 (34.4), FF +18.27 / +0.02 (46.0); max slew 171 / max cap 11; antennas 623 nets / 708 pins.
  So performance is unchanged by the repair. vm3_40 round 3 routing; then LVS etc. (chain_signoff.sh).
- **vm3_40 round 3 (02:59 Dec 21): short fixed too** (check_pg_short.py OK, 0 probe cells). Corners
  (corners_vm3_40_eco3.log): SS −28.03 / +0.45 (14.7 MHz), TT +4.21 / +0.10 (27.9), FF +17.28 / 0.00 (44.0; hold has
  no margin at all); max slew 141 / max cap 10; antennas 665 nets / 757 pins.
- **LVS ps40 round 4: "Circuits match uniquely"** (magic extract + netgen, ~/eda/runs/so_ps40/lvs/lvs2.{log,rpt}):
  189,973 devices and 191,856 nets on both sides. Limits: the 3 SRAMs are black boxes (LEF abstract), and conb_1 has a
  property error (poly resistor l 0.045 extracted vs 0.5 in the PDK SPICE: PDK tie-cell model, not our wiring).
  The first run failed by 29 nets because netgen ignores case and merged u_attn.S/s and u_ssm.S2/s2 in the netlist:
  run rtl/chip/sky130/lvs_uncase.py on the powered netlist first. chain_signoff.sh does not do this, so its vm3_40
  LVS will show the same false mismatch: redo netgen there with pwr_uc.v (as lvs2.tcl).
- GLS of the repaired ps40 netlist (sampler, TEMP=24): 3/3 tokens match (~/eda/runs/so_ps40). vm3_40's GLS (4/4) predates
  its round 3 re-route (6 probe → buf_8 swaps). LVS vm3_40 round 3: "Circuits match uniquely" (so_vm3_40/lvs/lvs2.log).
- **Magic DRC ps40 round 4: 5,819 errors, all licon.8a (met3/met5/via/overlap errors went away with the probe cells).**
  Cause found: every instance of 3 cells (buf_16 2,889 × 2, clkdlybuf4s18_1 25, a2111oi_0 14). ORFS's platform GDS is an
  older sky130_fd_sc_hd whose poly lacks a 20 nm extension over a contact there; the PDK's copies are clean alone.
  config.mk now merges the PDK's GDS (`override GDS_FILES`; STEPS=gds, no re-route; 11 cells differ, poly/contact/marker
  layers). Both GDS regenerated 05:58 Dec 21.
- New rtl/chip/sky130/signoff.sh (short check + LVS + DRC, exit 0 only if all pass), running on both layouts:
  ~/eda/runs/chain_final.sh → chain_final.log, results in ~/eda/runs/signoff_{ps40,vm3_40}/. Do not edit it while running.
- **signoff.sh ps40: PASS (08:02 Dec 21): no VDD/VSS short, LVS "Circuits match uniquely", magic drc(full) TOTAL 0**
  (~/eda/runs/signoff_ps40). The PDK cell GDS removed all 5,819 licon.8a errors and the conb_1 LVS property error.
  SRAM macros are LEF abstracts in both checks. vm3_40 is running (chain_final.log; expected ~10:05). Next for ps40:
  antennas (623 nets), hold repair with the FF library, vccd1/vssd1 pins, wrapper + precheck; each needs a new signoff.sh.
- Layout files are now in the repo: rtl/chip/sky130/layouts/{ps40,vm3_40}/ (GDS + netlist as .xz, LVS/DRC/corner results,
  README.md with the comparison). DEF/ODB/SPEF stay in ~/eda/orfs-2024/flow/results (too big; regenerate with the flow).
- **signoff.sh vm3_40: PASS (10:03 Dec 21)**: no short, LVS match (191,112 devices, 193,992 nets), magic DRC TOTAL 0. Both
  layouts are committed and pushed (ps40 in ee7b070, vm3_40 in the commit after it).
- **A7 antennas, ps40: 623 → 0 nets without re-routing (Dec 21).** New rtl/chip/sky130/ant_stub.py (planner) + ant_stub.tcl
  (applier): a diode_2 replaces filler next to the gate (or anywhere along the gate's node below the violating layer) and
  a short met1/met2 stub or via drop joins it; every stub is spacing-checked against all other nets. Two rounds:
  round 1 764 diodes (24 nets left), round 2 28 diodes → check_antennas 0 nets / 0 pins. Files: results/.../ps40/
  8_1_ant.*, 8_2_ant.* (= the good one; RCX: TT +10.97 / +0.12, slew 186, cap 11); work dir ~/eda/runs/ant.
  Dead end first: DRT 2.0-12381 re-routes every net in its first pass (single_step ripup mode 0 ignores open nets), and
  misreads existing wires with explicit extensions (DRT-1010), so no incremental routing with this version.
  Still to do on 8_2_ant: hold margin, vccd1/vssd1 pins, swap in, signoff.sh, corners, GLS.
- **ps40 hold + power pins (Dec 21, finish_eco.tcl → 8_3_fin.odb):** 9 delay cells swapped in place for clkdlybuf4s50_1 (same
  footprint, contacts checked): FF hold +0.015 → +0.17 ns, TT +0.23, SS +0.40, setup unchanged (−16.13 / +10.97 / +18.27).
  Top-level pins VDD (313 met4/met5 straps) and VSS (307) added; the wrapper maps them to vccd1/vssd1
  (PDN_MACRO_CONNECTIONS). Antennas still 0. Final GDS + signoff.sh + corners + GLS: ~/eda/runs/ant/final.sh → final.log,
  results in ~/eda/runs/signoff_ps40_v5. If a WSL restart kills it: rerun final.sh (needs only 8_3_fin.odb).
- **ps40 v5 first sign-off FAILED LVS (Dec 21 17:00): 14 antenna stubs shorted a neighbouring net** (layout 13 nets fewer;
  diodes merge 2414 vs 2418; no supply short). Cause: ant_stub.py clear() looked only in the 7 µm grid cell at the
  centre of each new shape, so a long stub missed metal near its ends (also 188 spacing violations). Fixed: clear() scans
  every cell the shape covers. New independent checker ~/eda/runs/ant/chk/chk.py: every stub of a plan against all
  other nets' shapes in the result DEF (SHORT / spacing < 0.14 µm). Redone from 7_2_eco4_route (redo.sh): round 1 771
  diodes (2 pins left), round 2 6 diodes → 777 diodes, 0 antennas, chk 0 short / 0 spacing; RCX TT +10.97 / +0.12,
  slew 180, cap 11. Then fin.sh (hold swaps + pins) and final.sh again (chain2.sh). Bad run kept in
  ~/eda/runs/signoff_ps40_v5bad and ~/eda/runs/ant/v4bad.
- **Second v5 sign-off (Dec 21 19:50): short check pass, LVS match (190,531 devices / 191,856 nets), but Magic DRC 584**
  (met1.2 551, met2.2 21, met1.7 12), all at 79 stubs. Cause: the planner ignored the net's OWN metal, but Magic checks
  spacing within a net too (notches < 0.14 µm against the gate's wire, 68 stubs), stubs crossing their own net's metal
  closed small holes (met1.7), and one L-stub's end via pad came 0.125 µm from its own first segment. Fixed in
  ant_stub.py: clear(at=start) counts own shapes (only the metal containing the start point may be touched), notch()
  checks the path against itself. chk.py reproduces all 79 from the DEF (selfspace / selfnotch). Third run
  (redo.sh + chain2.sh, Dec 21 ~20:20); bad results kept in ~/eda/runs/signoff_ps40_v5drc, ~/eda/runs/ant/v5drc.
- **Fourth run (Dec 21 21:22): two more planner/checker bugs found and fixed before sign-off.** (1) OpenROAD writes an
  appended stub as ONE DEF statement, a chain of points ending in the via (`met1 ( a ) ( b ) ( * y ) ( x * ) L1M1_PR_MR`);
  the parser read only the first segment and dropped the via, so rounds 2+ (and chk.py) did not see earlier stubs' later
  legs or end vias. Found when round 4 closed a met1 loop (hole) with a round-3 stub; then a real 0.03 µm gap from a
  round-2 stub to a round-1 via pad on net1919. split_chain() fixes it (round-1 router wires were single segments,
  round 1 unaffected). (2) A met2 hop's start via pad was not notch-checked against the stub's later legs (one met2.2
  on the DRC run). chk.py now reproduces all 79 DRC stubs of the failed run and passes 0 on round 1 and on the new
  rounds; it exempts sibling stubs sharing a contact and the stub's own added vias. ant_stub.py: ANT_REACH / ANT_ROWS
  widen the along-the-node search (used from round 3: 10 µm, 2 rows). Result: rounds 1-3, 763 + 12 + 4 = 779 diodes,
  0 antennas, chk 0, TT +10.97 / +0.12 (before hold swaps), slew 179, cap 11 → fin.sh (8_r3_ant → 8_3_fin) and final.sh
  via ~/eda/runs/ant/redo2.sh, log redo2.log / final.log.
- **ps40 final (v5, Dec 22 00:28): SIGNOFF PASS.** No VDD-VSS short; LVS match (190,531 devices / 191,856 nets); Magic DRC
  TOTAL 0; GLS 3/3 tokens; 0 antenna violations (779 diodes); corners SS −16.13 / +0.40, TT +10.97 / +0.23,
  FF +18.27 / +0.17; top-level VDD/VSS pins; slew 179 / cap 11 remain (were 186 / 11). Packed files in
  ~/eda/runs/ant/pkg (GDS/netlist .xz, drc.rpt, lvs_result.txt, corners.txt, SHA256SUMS), not yet in layouts/ps40.
  Checker now in the repo: rtl/chip/sky130/ant_check.py. Next: user decision on commit/push; then vm3_40 the same way
  (optional), Caravel wrapper (LibreLane) + precheck.
- **Committed as rtl/chip/sky130/layouts/ps40_v2 (Dec 23), alongside ps40 and vm3_40** (user's choice), with layout.png
  (KLayout render of the GDS: die with the 779 new diodes marked, and one gate's 8 diodes + stubs).

## 2026-12-24 — power from the gate-level simulation, docs on ps40_v2, PLAN.md removed
- A5: OpenSTA's read_power_activities matches VCD pins only, but the GLS dumps nets (223 annotated). New
  `rtl/chip/sky130/vcd_activity.py` counts each net's toggles per clock and high time (2.3 GB VCD, ~15 min);
  `power_vcd.tcl` with ACT=<tsv> sets them on every driver pin (189,532 pins, 114 nets not found).
  ps40_v2 (1 token, 71,720 cycles; 160,023 of 188,198 nets toggle; mean 2.18%/clock): **8.26 mW** at 25 MHz TT
  (macro 4.25 analytical, comb 3.10, clock 0.53, seq 0.38) vs 19 mW at a uniform 10%. `collect_results.py`
  (FLOW_VARIANT=ps40 ACT=~/eda/runs/power_v2/act.tsv) stores it as power_gls in docs/pnr_results.json.
- docs.pdf / README / MOS-CHIP.md now describe ps40_v2: 74,000 clk/token (64-token mean, bit-exact at T = 24 and
  T = 0; ~/eda/runs/cyc_ps40), 169 tok/s at 12.5 MHz, 211 at 15.625 MHz (meets SS), 338 at 25 MHz TT; corner table
  from ps40_v2; verification ladder has "Physical checks" done, "Foundry sign-off" = wrapper + precheck pending.
- PLAN.md removed (user: drop .md files no longer updated). CONTINUE.md stays (this list).
- D1 result (Dec 24): 90 min QAT from s98k at --seq 1024 (batch 4, lr 2e-4, warmup 100; experiments/nano/s98k_qat1024,
  image build/nano_q1024, ~/eda/runs/d1_q1024.sh). Standard eval (2048 chars): chip loss **0.753** (tapeout 0.790, q512
  0.770), fp 0.746, acc 78.1% (77.4%), top-1 agree 87.8%. Long context (results_kv_q1024.json, 1024 chars, 8 segs):
  0.794 (tapeout 0.810, q512 0.828); by position 1.181 / 0.564 / 0.765 / 0.833 for 0-32 / 32-128 / 128-512 / 512-1024
  (tapeout 1.196 / 0.594 / 0.779 / 0.849). Better in every range, so training length was the issue. Same image shape
  (97,280 weights, VMEM 3,786 words), so it drops into the same RTL, but the ROM changes: a new synthesis, layout and the
  full antenna / hold ECO + sign-off. Candidate for the next layout, user decision.
- D2 result (Dec 24; ~/eda/runs/d2_chain.sh): hybrid (summary + top-64 attention-scored old tokens + recent) on 0.5B,
  full grid: 3/24, all at 90% depth (summarize: 3/12). Qwen2.5-1.5B at 2k / budget 512, 3 depths x 2 trials:
  summarize 3/6 and hybrid 3/6, the same trials (depth 10% 1/2, 50% 0/2, 90% 2/2): the first early-needle hits.
  Results: experiments/results_compaction_{hybrid,summarize_1p5b,hybrid_1p5b}.jsonl; logs compaction_*_1p5b.log.
  Written up in ARCH.md §6; D3 deferred there.
