# MoS test chip: hardwired 16×16 INT4 matvec (Tiny Tapeout format)

The first fabricatable piece of the model-on-silicon chip. It has 256 INT4 weights hardwired in ROM, 4 shared MAC
lanes, and the INT8 requant constants hardwired too. It uses the Tiny Tapeout pinout: 8 inputs, 8 outputs and 8
bidirectional pins, through a byte-serial protocol (see `tt_um_mos_matvec.sv`).

## Step 1: wrapper + verification ✅
- `build_tt.py` generates the core from `mos/weights2rtl.py` (`latch_x=0`: the wrapper holds x stable, which saves
  128 flops), then simulates the **full pin protocol** in Verilator.
- Result: 100 vectors × 16 outputs, **0 mismatches** against `mos/numerics.py`. START→DONE takes 63 clocks.
  `-Wall` lint is clean.

## Step 2a: real standard-cell synthesis ✅ (`synth_cells.py`, Yosys + ABC, liberty files from ORFS)

| | SKY130 (realistic) | ASAP7 7nm-class (predictive) | 3nm (projected) |
|---|---:|---:|---:|
| Standard cells | 5,692 | 4,816 | 4,816 |
| Flip-flops | 319 | 319 | 319 |
| Cell area | **32,781 µm²** | **579 µm²** | **~200 µm²** |
| Logic delay (pre-layout, no wires) | 11.8 ns | 2.28 ns | ~1.75 ns |
| ~f_max (pre-layout) | ~85 MHz | ~440 MHz | ~570 MHz |
| Area ratio vs SKY130 | 1× | 57× smaller | ~164× smaller |

- **SKY130:** the cells take 183% of one Tiny Tapeout tile (161 × 111.52 µm). At ~60% placement utilisation that's
  about 3 tiles, so the target is a **2×2 tile** (334.88 × 225.76 µm). The target clock is 50 MHz with good margin.
- **3nm projection:** ASAP7 numbers divided by ~2.9× for density and ~1.3× for speed (published 7→5→3 nm foundry
  scaling). These are **estimates**. No open, OpenROAD-supported 3nm PDK exists. Academic 3nm kits do exist
  (FreePDK3, PROBE3.0), but they aren't integrated with the flow.

## Step 2b/3, version A: SKY130 through Tiny Tapeout ✅ ready to push (`~/tt-mos-matvec`)
- A repo built from the official `ttsky-verilog-template` (shuttle ttsky27a), with sources, `info.yaml` (2×2 tiles,
  50 MHz), datasheet `docs/info.md`, and a pin-level cocotb test against a pure-Python golden model
  (`test/golden.py`).
- The RTL test passes locally in Icarus (TT's CI simulator): **15/15 vectors bit-exact**. The same test also runs as the
  gate-level test in CI.
- On push, Tiny Tapeout's GitHub Actions run LibreLane (place and route on SKY130), precheck, DRC/LVS, the gate-level
  test, and a 3D viewer. That's where the real SKY130 GDS is produced.

## Step 2b/3, version B: ASAP7 place & route → GDSII ✅ (theoretical / future reference)
Flow: OpenROAD-flow-scripts `19326a2` (Feb 2024), pinned to match the conda OpenROAD `2.0-12381-g01bba3695`, plus
Yosys 0.66 and KLayout 0.28.17 (Ruby build, for DRC). The environment is in `~/eda/orfs-env.sh`. Outputs are in
`flow/asap7/out/`.

| Metric | ASAP7 (7nm-class, real P&R) | 3nm (projected: ÷2.9 area, ×1.3 speed) |
|---|---:|---:|
| Die | 34.7 × 34.7 µm (1,205 µm²) | ~20 × 20 µm |
| Std-cell area | 466 µm² (44% utilization) | ~160 µm² |
| Instances (incl. tap/fill) | 10,510 | |
| Clock | **400 MHz, timing met** (critical path 2,489 ps, slack +60 ps) | ~520 MHz |
| Setup / hold / slew / cap / fanout violations | **0 / 0 / 0 / 0 / 0** | |
| Detailed-route DRC | **0** | |
| Power (default activity estimate) | 61 mW | |
| GDSII | `out/6_final.gds` (4.7 MB) | |

**Full KLayout ASAP7 DRC deck: 2,307 markers.** That's not clean, but compare it with ORFS's own `gcd` reference design
in the same flow: it gets 488 markers, dominated by the same two power-grid via-stack rules (V4.M5.AUX.2, V2.M3.AUX.2).
For us those two rules account for 2,178 markers, and they scale with die size. That leaves about 129 minor
spacing/via markers (M4.S.5, M1.S.6, V1.S.4 and others) that are worth cleaning up. ASAP7 can't be fabricated
anyway, so this version is an architecture reference only.

**Critical path:** a register-to-register path through about 59 full-adder cells, so it's arithmetic. The prime
suspect is the requantize step, a 16×17-bit multiply into a 48-bit adder chained after the last MAC add. This is
**not yet confirmed by name**: flattening removed the register names. A hierarchical synthesis run
(`SYNTH_HIERARCHICAL=1`) would confirm it. If it is the requantize step, pipelining it by one stage is the obvious
timing fix on both nodes.

## Reproduce
```
.venv/bin/python rtl/tt/build_tt.py        # step 1
.venv/bin/python rtl/tt/synth_cells.py     # step 2a (needs ~/eda/orfs platform data)
source ~/eda/orfs-env.sh && make -C $FLOW_HOME $ORFS_MAKE_ARGS DESIGN_CONFIG=$PWD/rtl/tt/flow/asap7/config.mk [drc]
cd ~/tt-mos-matvec/test && PATH=~/llm-asic/.venv/bin:$PATH make     # TT cocotb test
```
