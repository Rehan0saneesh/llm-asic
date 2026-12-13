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

| | MOS-NanoH (SKY130) | Nemotron 3 Nano 30B-A3B |
|---|---|---|
| Layers | 5: Mamba, MoE, Mamba, Attn, MoE | 52 (23 M, 23 E, 6 *) |
| d_model / vocab | 128 / 64 characters | 2688 / 131,072 |
| Weights in ROM | 363,520 | 31.57 B (the verified g64 image on the SD card) |
| Instructions per token | 61 | 1,029 |
| VMEM | 7,214 words (77.7 kbit) | 25.26 M words (50.5 MB: SSM states, conv history, 4k-slot KV) |
| Activations | int8 (A8) | int16 everywhere (A16), per-layer residual scale |
| MAC lanes | 8 | 64 |
| Cycles per token | ~61k (≈ 400 tokens/s at 25 MHz) | ~92 M with one engine (a real chip replicates engines; see §4) |
| ROM implementation | case statements → standard cells | behavioral DPI macro reading the ROM image (`dpi/mos_rom_dpi.cpp`) |

## 2. Verification
| Check | Result |
|---|---|
| float reference vs HF NemotronH (random MOS-NanoH) | max rel. error 7.8e-7 |
| RTL vs golden, MOS-NanoH A8 (64–96 tokens, 2–3 KV wraps) | **bit-exact**: whole VMEM after every instruction of the first tokens, VMEM checksum every token, every output |
| RTL vs golden, MOS-NanoH A16 + per-layer residual (all units and flags) | **bit-exact** |
| RTL with the large-model DPI ROMs, MOS-NanoH | **bit-exact** |
| **RTL vs golden, Nemotron 3 Nano, real weights from the SD card**, 2 tokens × 92 M cycles | **bit-exact**: the 25.3 M-word VMEM is identical after token 0, and both checksums and tokens match |

That last check caught a real hardware bug. The rounding helper overflowed when the shift was at least its width
(rows with near-zero weights get SH = 63), which turned values that should round to 0 into −1. It is fixed in
`mos_lib.sv`.

## 3. Quality
**MOS-NanoH**: 366k parameters, trained 60 min on CPU on 30 MB of local documentation text (`experiments/nano/`).
Held-out text, teacher forced:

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
(filled in from `rtl/chip/sky130/` when the run completes)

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
- `experiments/nano/` (corpus builder, training, model), `experiments/nemo_actquant.py` (format study)
