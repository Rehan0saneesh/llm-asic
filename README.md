# llm-asic

Model-on-silicon (MoS) LLM chips: the weights are hardwired into the chip (ChatJimmy / Taalas HC1 style), and all
working state (activations, recurrent state, KV cache) lives in on-die SRAM. There is no external memory.

**Where it stands** (full write-up: `docs.pdf`, built by `docs/make_docs_pdf.py`; running notes and the to-do list:
`CONTINUE.md`):
- **One process-independent full-chip RTL** (`rtl/chip/`): a microcoded vector machine with matvec, norm/LUT, conv,
  Mamba-2 SSM, attention and MoE-router units. Everything model-specific is a ROM generated from a compiled model.
- **Nemotron 3 Nano 30B-A3B** compiled for it and verified bit-exact in RTL simulation with the real weights (the
  hand-off package for an advanced-node partner; it is a multi-die chip, not something this repo can fabricate).
- **MOS-NanoH on SKY130**: a 98k-weight model with Nemotron's architecture, laid out as a ChipFoundry Caravel user
  project: 0 DRC after routing, 25 MHz at the typical corner (~362 characters/s; ~14.5 MHz at the slow corner),
  GDS produced with OpenROAD. This layout (vm3_40) and the variant with the on-chip sampler (ps40) pass
  Magic DRC (0 errors) and LVS with the SRAM macros as black boxes; both are in `rtl/chip/sky130/layouts/`. A third,
  ps40_v2 (the tapeout candidate), is ps40 with 0 antenna violations (779 diodes added after routing), +0.17 ns
  fast-corner hold margin and VDD/VSS pins.
  **Not manufacturable yet:** the Caravel wrapper hardening and ChipFoundry precheck are still open (and vm3_40 still has
  its antenna violations and thin hold margin).
- **Host side** (`host/`, `firmware/`): a USB-C bridge (RP2040) and Caravel firmware speaking one serial protocol,
  and a host tool; verified in co-simulation against the chip RTL. See `host/README.md`.

## Quick start
```
python3 -m venv .venv && .venv/bin/pip install numpy torch transformers safetensors reportlab matplotlib pypdfium2
.venv/bin/python host/mos_host.py --backend golden --prompt "permission is hereby granted, "   # the chip's model
.venv/bin/python rtl/chip/sim_chip.py build/nano/image.pkl --sram                          # RTL vs golden (Verilator)
python3 perf_model.py big | small | scale                                                  # chip-family estimates
```
Verilator, Yosys and Icarus Verilog are needed for the RTL checks; the SKY130 flow (OpenROAD-flow-scripts, PDK via
ciel, toolchains) is described in `CONTINUE.md` and `docs.pdf` §11.

## Layout
| Path | What |
|---|---|
| `PLAN.md`, `ARCH.md` | the chip family (MOS-1M, MOS-C with a Compaction Engine), stages, microarchitecture |
| `perf_model.py` | area / speed model (stdlib only) |
| `mos/` | integer numerics, the matvec RTL generator, Nemotron ROM compiler |
| `mos/chip/` | the chip spec / bit-exact golden executor (`isa.py`), compiler, float reference, model builds |
| `rtl/chip/` | full-chip RTL, ROM generators, Verilator checks; `caravel/` (Caravel core, testbench, pad defaults); `sky130/` (synthesis, place and route, repair, multi-corner STA, power, gate-level sim) |
| `host/`, `firmware/` | protocol, host tool, RP2040 USB-C bridge, Caravel firmware, co-simulation |
| `experiments/` | model training (`nano/`), Nemotron numerics studies, KV-compaction studies |
| `docs/` | reports (`MOS-CHIP.md`, `NEMOTRON-ON-MOS.md`, `MOS-32B-1M.md`) and the PDF generator |
| `build/` | compiled chip images and generated ROMs |
