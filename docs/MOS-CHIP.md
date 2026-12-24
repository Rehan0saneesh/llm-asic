# The MoS full chip in Verilog: a SKY130 mini-model and Nemotron 3 Nano

**Request:** "apply this to verilog, so that i can actually fabricate the chip (the 130nm and 2nm processes)".

**What is possible:**
- The full 31.6B-weight Nemotron cannot be fabricated on 130 nm. Even our dense ROM logic (~2 µm² per weight on
  SKY130) would need tens of thousands of maximum-size dies.
- 2 nm has no public PDK (TSMC N2, Samsung SF2, Intel 18A and Rapidus all require a company under NDA, and a mask set
  costs tens of millions of dollars).

You chose **RTL + SKY130 mini-model**:
1. one process-independent, synthesizable full-chip RTL;
2. that RTL configured for **Nemotron 3 Nano**, verified bit-exact in simulation against the real weights on the SD
   card (the package a 2 nm partner would harden);
3. the same RTL configured for **MOS-NanoH**, a miniature model with Nemotron's exact architecture, laid out on
   **SKY130** as a Caravel user project for a ChipFoundry shuttle.

## 1. One RTL, two chips
`rtl/chip/` (see `rtl/chip/README.md`) is a microcoded vector machine with these parts:
- a sequencer
- MATVEC: INT4 weights, an 8-bit multiplier per group, per-row requant
- NORM, LUT (plain or interpolated), EWMUL, ARGMAX
- the Mamba-2 CONV and SSM units, ATTN, the MoE ROUTER
- one VMEM

Everything model-specific is a ROM: weights, multipliers, requant constants, tables, constants and the microcode.
The spec is `mos/chip/isa.py`, a bit-exact golden executor. The compiler is `mos/chip/compile_chip.py` (static
scales from calibration with `mos/chip/fpref.py`, the float reference, which matches HF NemotronH to 8e-7).

| | MOS-NanoH s98k (SKY130 tapeout) | Nemotron 3 Nano 30B-A3B |
|---|---|---|
| Layers | 5: Mamba, MoE, Mamba, Attn, MoE | 52 (23 M, 23 E, 6 *) |
| d_model / vocab | 64 / 64 characters | 2688 / 131,072 |
| Weights in ROM | 97,280 (archived h366k: 363,520) | 31.57 B (the verified g64 image on the SD card) |
| Instructions per token | 61 | 1,029 |
| VMEM | 3,786 words (5,066 bytes) | 25.26 M words (50.5 MB: SSM states, conv history, 4k-slot KV) |
| Activations | int8 (A8) | int16 everywhere (A16), per-layer residual scale |
| MAC lanes | 8 | 64 |
| Cycles per token (64-token mean) | 23.0k flop VMEM / 69.0k SRAM VMEM, 3-clock step (≈ 362 tokens/s at 25 MHz); 74.0k with PIPE = 1 and the sampler (the ps40_v2 tapeout candidate, ≈ 338 tokens/s at 25 MHz; the first layout: 46.0k, 2-clock step, ≈ 217 tokens/s at 10 MHz) | ~92 M with one engine (a real chip replicates engines; see §4) |
| ROM implementation | case statements, weight ROM in 48 banks of 256 words → standard cells | behavioral DPI macro reading the ROM image (`dpi/mos_rom_dpi.cpp`) |

## 2. Verification
| Check | Result |
|---|---|
| float reference vs HF NemotronH (random MOS-NanoH) | max rel. error 7.8e-7 |
| RTL vs golden, MOS-NanoH A8 (64–96 tokens, 2–3 KV wraps) | **bit-exact**: whole VMEM after every instruction of the first tokens, VMEM checksum every token, every output |
| RTL vs golden, s98k QAT, flop and SRAM VMEM (2- and 3-clock step), 48-bank weight ROM (64 tokens); Caravel core 64/64 | **bit-exact** |
| RTL vs golden, MOS-NanoH A16 + per-layer residual (all units and flags) | **bit-exact** |
| RTL with the large-model DPI ROMs, MOS-NanoH | **bit-exact** |
| **RTL vs golden, Nemotron 3 Nano, real weights from the SD card**, 2 tokens × 92 M cycles | **bit-exact**: the 25.3 M-word VMEM is identical after token 0, and both checksums and tokens match |

That last check caught a real hardware bug. The rounding helper overflowed when the shift was at least its width
(rows with near-zero weights get SH = 63), which turned values that should round to 0 into −1. It is fixed in
`mos_lib.sv`.

## 3. Quality
**MOS-NanoH** comes in two sizes (`experiments/nano/nano_config.py` presets). **s98k** (98,048 matrix weights, d_model
64) is the SKY130 tapeout model, because the first version, **h366k**, did not route in the Caravel area (§5); h366k
is archived in `experiments/nano/h366k/` and `build/nano_h366k/`. s98k trained in float lost 0.32 nats/char to int4
weights (chip 0.973), so it was fine-tuned for 20 min with quantization-aware training (`train_nano.py --qat`: the
chip's grouped int4 quantizer with a straight-through gradient):

| | Float | Chip A8 | Chip next-char acc. | Top-1 agree |
|---|---:|---:|---:|---:|
| h366k (archived) | 0.570 | 0.624 | 81.4% | 93.3% |
| s98k, float training | 0.652 | 0.973 | 71.7% | 80.7% |
| **s98k + QAT (tapeout)** | 0.747 | **0.790** | 77.4% | 88.7% |

h366k in more detail. Held-out text, teacher forced:

| | Float | Chip A8 (SKY130 build) | Chip A16 |
|---|---:|---:|---:|
| Loss (nats/char) | 0.570 | 0.624 | 0.615 |
| Next-char accuracy | 82.9% | 81.4% | 81.7% |
| Top-1 agreement with float | | 93.3% | 93.6% |

The chip's greedy continuation of "the software is provided " is *"as is" … of any kind, express or implied,
including but not limited to the warranties o…*. It learned the license boilerplate that dominates the corpus.

**Nemotron 3 Nano on the integer chip.** Making it work needed three numerics changes, all now in the RTL:
1. **int8 static activations destroy it.** In a fake-quantization study over 8 tokens and 52 layers
   (`experiments/nemo_actquant.py`), top-1 agreement was 0–38% with int8 activations, 75% with int16 inputs to the
   matrix units only, and 100% with int16 everywhere plus per-layer residual scales. The tables gained 257-knot
   linear interpolation for int16 inputs.
2. **The residual needs one scale per layer.** Its range runs from ~0.01 (embeddings) to ~1000 (deep layers). A
   rescale op runs between layers.
3. **The SSM needs per-head state scales and per-group output scales.** Its output varies by more than 1e5 between
   gated-norm groups, and per-layer int16 gave a 30–65% gated-norm error. Per-group scales cancel inside the group
   RMSNorm, which also gets a per-group epsilon. The error dropped to about 1%.

Result: the per-layer integer error with teacher forcing is 0.1–10% on 49 of 52 layers. Layer 6's 68% is an
artifact of the metric: that MoE layer cancels most of the residual. Running fully on its own over 8 tokens:

| | Value |
|---|---|
| Top-1 agreement with the float model | **6/8 (75%)** |
| Next-token accuracy | chip 4/7, float 3/7 |
| Continuation of "The history of computing is a story of" (teacher forced) | chip: " the of the is a rich of relent"; float: " user of the hardware a rich of relent" |

This is a small sample. A real benchmark needs a GPU machine: the golden runs at about 1 minute per token on this
laptop.

## 4. Getting it fabricated
**SKY130 (you can do this):** `rtl/chip/caravel/README.md`.
- Hardened core: `rtl/chip/sky130/`. Synthesized with Yosys/ABC to sky130_fd_sc_hd: **4.51 mm² of cells**. Placed
  and routed with OpenROAD in a 2.90 × 3.50 mm die, inside Caravel's 2.92 × 3.52 mm user area.
- P&R results: see §5.
- Submission is a ChipFoundry Caravel shuttle: their template, their LibreLane hardening and precheck, ~$15k per
  slot as recently reported.

**2 nm (needs a foundry partner):**
- The deliverable is the process-independent RTL (`rtl/chip/*.sv`) plus the Nemotron configuration on the SD card,
  in `/mnt/sdcard/models/nemotron3-nano-mos-chip/`:
  - `image.pkl` (compiled image)
  - `rtl/gen` (sizes and behavioral ROMs)
  - `rtl/run` (requant, tensor table, LUT, CROM and microcode files)
  - `calib.json`
- Plus the ROM bit image `nemotron3-nano-mos-rom-g64/`. A 2 nm team would:
  1. replace `mos_wrom`/`mos_krom`/`mos_rqrom` with their mask-ROM compiler output, generated from the same bits
     (the address mapping is in `dpi/mos_rom_dpi.cpp`);
  2. replace VMEM with SRAM macros;
  3. replicate the matvec, SSM and attention engines per layer for throughput. One engine at 64 lanes gives
     ~92 M cycles per token; the ChatJimmy-class target needs on the order of 10^4 lanes across dies;
  4. harden with their PDK.
- This repo can't do any of that without the PDK. ASAP7 remains the open predictive stand-in.

## 5. SKY130 place and route
ORFS `19326a2`, OpenROAD 2.0-12381, sky130_fd_sc_hd, die 2.90 × 3.50 mm (Caravel user area). The first routed
layout (run G, §5.2) ran at 10 MHz; the current one (run H, §5.3) at 25 MHz.
Driver: `rtl/chip/sky130/run_pnr_full.sh` from the committed netlist `rtl/chip/sky130/out/1_synth.v`.

### 5.1 History: what did not route
| Build | Result |
|---|---|
| h366k, VMEM in 77,680 flops (4.51 mm² cells) | placement needed a re-spread (DPL-0036); 25 MHz impossible (SSM update ~71 ns), 10 MHz met; CTS 81k sinks; **global route ~214k overflowing gcells**, uniform |
| h366k, VMEM in 5 OpenRAM macros (1.58 mm² cells) | CTS clean at 10 MHz; **global route 290k** (density 0.45, routability-driven) / **213k → 207k** (density 0.70 + re-spread, HPWL cut 72.6 → 48.8 m). Router capacity after PDN, macros and 20% derating ≈ 45 m; congested gcells ~2.8× over |
| s98k, monolithic weight ROM | **50.6k** (density 0.70): one hotspot = the weight ROM (found from the `w_addr`/`w_data` net boxes). 0.45 + routability-driven: 81.4k |
| s98k, 12 ROM banks × 1,024 words | 28.0k → 26.9k (0.70); 17.9k → 16.3k, stalls (0.50, layer adjustment 0.10) |

The root cause was the hardwired weight ROM as random logic: ABC optimizes a monolithic case ROM as one shared
cluster whose local wire density SKY130's five metal layers cannot carry. The fixes were a smaller model (h366k is archived)
and **banking the ROM** (`gen_chip.py banked_rom`, default 256-word banks, bit-exact). Total HPWL is only
~6–7.5 m in every s98k run, so the problem was local.

### 5.2 The first routed build (run G): s98k, SRAM VMEM with a 2-clock step, 48 ROM banks
Settings (now the `config.mk` / script defaults): PLACE_DENSITY 0.40, routability-driven off, incremental re-spread
after resizing (on by default, density 0.40), global-route layer adjustment 0.10 with met1 0.30 / met2 0.20
(`fastroute.tcl`), cell padding 3 sites per side (global and detailed placement).

| Stage | Result |
|---|---|
| Synthesis | 1.20 mm² cells, 179,053 cells (weight ROM 48 × ~1.1k cells), 2,759 flip-flops, 3 SRAM macros (0.85 mm²) |
| Placement | 3,797 buffers; ~27% utilization incl. macros |
| CTS | 72 (clk) + 2,694 (gclk) sinks; worst slack +16.3 ns, TNS 0 |
| Global route | **0 overflow** (iterations 5/10/15: 502 / 62 / 6); 13.6 m of wire, 18.6% track usage; worst slack +16.0 ns |
| Detailed route | **0 DRC violations** after 21 iterations (228,734 → 21,660 → 1,003 → 100 → 6 → 0, ~75 min); 13.7 m of wire |
| Post-route repair | `post_route_eco.tcl`, 2 rounds on the RCX-extracted violators: 291 buffers on 275 nets, 27 resizes, 775 diodes; re-routed to 0 DRC |
| Timing (TT, 10 MHz) | setup worst slack +23.02 ns, TNS 0; hold +0.18 ns |
| Electrical | max slew / cap / fanout: 45 / 1 / 0 pins (before repair 1,233 / 86 / 0) |
| Power (estimate) | ~7 mW at 10 MHz at 10% switching activity (5.0–11.3 mW for 5–20%, `power.tcl`). The 2.9 mW reported earlier used OpenSTA's default activity, which left the logic nearly idle |
| Antenna (routed wires) | **677 nets / 790 gate pins violate**: not clean, left to LibreLane re-hardening |
| GDS | `rtl/chip/sky130/out/pnr/6_final.gds` (366 MB, not in git) |

Detailed routing needed cell padding. Without it (run E) the dense ROM banks gave 668k violations, mostly met1
shorts, still 504k after two one-hour iterations. Padding 2 converged to ~140 and stalled in one 200 × 120 µm spot of
high-fanout bank-select nets; padding 3 routes clean.

Post-route repair: the flow's pre-route repair estimates wire capacitance from placement / global routes, 2.5–3×
below the extracted value on the long ROM bank-select and address nets (coupling in the dense ROM), so those drivers
ended over the slew limit. `post_route_eco.tcl` repairs only the nets that fail after extraction (others dont_touch,
wire cap ×3). Gotchas in this OpenROAD build: `repair_design` on SPEF alone falls back to wire-load models and resizes
~21k cells; `global_route` in the same session drops all detailed wires; post-route diodes get connected through met3
and don't protect met1/met2.

Antennas: ORFS checks only the global routes (8 nets). `antenna_dr.tcl` (now run by the flow) checks the routed
wires: 430 nets in the first layout, 677 after the repair (mostly met1 / met3 side-area ratios). The submission flow
(LibreLane, with diode insertion before routing) has to fix these; see `docs.pdf` §9.

### 5.3 The current build (run H): registered SRAM read data, 25 MHz
`mos_chip` `VM_SRAM = 2`: a unit step is three clocks and the SRAM read data is registered at the end of the second,
so logic fed by it gets a full clock instead of half (OpenRAM drives read data after the falling edge). Same flow
settings as run G, `constraint.sdc` at 40 ns. ORFS variant `vm3_40`.

| Stage | Result |
|---|---|
| RTL | bit-exact vs golden over 64 tokens, 68,984 clk/token; Caravel core 64/64 |
| Synthesis | 1.20 mm² cells, 179,726 cells, 2,776 flip-flops, 3 SRAM macros |
| Placement / CTS | worst slack +3.48 / +2.50 ns at 40 ns; critical path SRAM read register → vec LUT → SRAM write port (~35 ns), f_max ≈ 28 MHz |
| Global route | 0 overflow |
| Detailed route | **0 DRC violations** after 23 iterations (230,428 → 21,373 → 1,487 → 97 → 15 → 0) |
| Timing (TT, 25 MHz, extracted) | setup worst slack **+4.14 ns**, TNS 0; hold +0.20 ns |
| Electrical | max slew / cap / fanout: 1,209 / 51 / 0 pins (no post-route repair run; see run G) |
| Power (estimate) | ~19 mW at 25 MHz at 10% activity (13–32 mW for 5–20%) |
| Antenna (routed wires) | 452 nets / 491 gate pins: left to LibreLane |
| Throughput | **~362 tokens/s** (run G: ~217) |
| GDS | `rtl/chip/sky130/out/pnr/6_final.gds` (not in git) |

The new mode also exposed a host-interface race (present but latent in the 2-clock mode): `busy` rose only at the
next gated-clock edge, so a host polling it right after a command could send the next command too early and lose a
token. `busy` now also covers a held command.

### 5.4 The tapeout candidate (ps40_v2): pipelined update, on-chip sampler, antenna repair
`mos_chip` with `PIPE = 1` (registered SSM / vector update, which takes the old SRAM-read → write-port path off the
critical path) and the Gumbel-max sampler. ORFS variant `ps40`, then a post-route ECO that does not re-route anything:
`ant_stub.py` / `ant_stub.tcl` place 779 antenna diodes in filler sites joined by short met1/met2 stubs,
`finish_eco.tcl` swaps 9 hold-path delay cells and adds VDD/VSS pins. Files: `rtl/chip/sky130/layouts/ps40_v2/`.

| Stage | Result |
|---|---|
| RTL | bit-exact vs golden over 64 tokens at T = 24 and T = 0, 74,000 clk/token mean (78,557 max) |
| Synthesis | 1.19 mm² cells, 178,363 cells, 2,913 flip-flops, 3 SRAM macros |
| Detailed route | 0 DRC violations; magic DRC 0 (SRAMs excluded); LVS match; no power-to-ground short |
| Timing (extracted, 40 ns) | setup slack SS −16.13 / TT +10.97 / FF +18.27 ns → f_max 17.8 / 34.4 / 46 MHz; hold +0.40 / +0.23 / +0.17 ns |
| Antenna (routed wires) | 0 violating nets (779 diodes) |
| Gate-level simulation | 3/3 tokens match the golden model |
| Power (TT, 25 MHz) | **8.3 mW** with the per-net switching activity of a one-token gate-level simulation (mean 2.2% of nets per clock; SRAM macros 4.25 mW from their analytical model); 19 mW at a uniform 10% |
| Throughput | ~338 tokens/s at 25 MHz (TT); 211 at 15.625 MHz, which meets all three corners |
| Open | Caravel wrapper hardening (vccd1/vssd1 to VDD/VSS), ChipFoundry precheck |

## Files
- `mos/chip/`:
  - `isa.py`: spec / golden
  - `compile_chip.py`: compiler
  - `fpref.py`: float reference
  - `build_nano.py`, `build_nemotron.py`: model builds
  - `debug_nemotron.py`: per-layer teacher-forced diagnostics
- `rtl/chip/`:
  - the units, `mos_chip.sv`
  - `gen_chip.py`, `gen_chip_dpi.py`: ROM generators
  - `sim_chip.py`, `tb_chip.sv`: verification
  - `dpi/`, `caravel/`, `sky130/`
- `experiments/nano/` (corpus builder, training with size presets and `--qat`, the s98k tapeout model; `s98k_fp/` float, `h366k/` archived 366k model), `experiments/nemo_actquant.py` (format study)
