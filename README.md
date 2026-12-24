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
  project with OpenROAD. The tapeout candidate is layout **ps40_v2** (pipelined units + on-chip sampler): Magic DRC 0,
  LVS match (SRAM macros as black boxes), 0 antenna violations, gate-level simulation matching the RTL, VDD/VSS pins;
  25 MHz at the typical corner (~338 characters/s; f_max 17.8 MHz slow / 34.4 MHz typical corner). It and two earlier
  layouts (ps40, vm3_40) are in `rtl/chip/sky130/layouts/`. **Not manufacturable yet:** the Caravel wrapper hardening
  and ChipFoundry's precheck are still open.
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
| `ARCH.md` | the chip family (MOS-1M, MOS-C with a Compaction Engine), microarchitecture, compaction research |
| `perf_model.py` | area / speed model (stdlib only) |
| `mos/` | integer numerics, the matvec RTL generator, Nemotron ROM compiler |
| `mos/chip/` | the chip spec / bit-exact golden executor (`isa.py`), compiler, float reference, model builds |
| `rtl/chip/` | full-chip RTL, ROM generators, Verilator checks; `caravel/` (Caravel core, testbench, pad defaults); `sky130/` (synthesis, place and route, repair, multi-corner STA, power, gate-level sim) |
| `host/`, `firmware/` | protocol, host tool, RP2040 USB-C bridge, Caravel firmware, co-simulation |
| `experiments/` | model training (`nano/`), Nemotron numerics studies, KV-compaction studies |
| `docs/` | reports (`MOS-CHIP.md`, `NEMOTRON-ON-MOS.md`, `MOS-32B-1M.md`) and the PDF generator |
| `build/` | compiled chip images and generated ROMs |
