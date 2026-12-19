# MOS-NanoH on SKY130 through a ChipFoundry Caravel shuttle

This folder turns the MoS full chip (`rtl/chip/`, configured for MOS-NanoH) into a Caravel user project. Caravel is
the SkyWater 130 nm harness used by ChipFoundry's chipIgnite / shuttle runs and by Tiny Tapeout's SKY130 runs.

## What is here
| File | |
|---|---|
| `mos_caravel_core.sv` | the user-project core: `mos_chip` + Wishbone registers + a standalone GPIO interface |
| `user_project_wrapper.v` | Caravel's fixed wrapper, instantiating the core (port list as in `caravel_user_project`) |
| `../sky130/config.mk`, `constraint.sdc` | OpenROAD-flow-scripts hardening of the core on `sky130hd` (25 MHz), with VMEM in 3 OpenRAM SRAM macros (`../sky130/mos_vmem_sram.sv`, `macro_place.tcl`) |
| `tb_caravel.sv`, `run_tb_caravel.sh` | core test: tokens over Wishbone (random clock phases) and GPIO, compared with the golden-checked run |
| `../sky130/out/` | hardened macro: GDS, LEF, netlist, reports (filled by the flow) |

## Host interface
- **Wishbone** at base `0x3000_0000` (Caravel management SoC firmware):
  - `0x00` W: feed token
  - `0x04` W bit0: sequence reset
  - `0x08` R: `{pos, ..., gpio_mode, done, busy}`
  - `0x0C` R: next token
  - `0x10` RW: sampling temperature tq = T × 16 (0 = greedy). Present only if the image has the sampler
    (`isa.add_sampler`; the routed layout does not have it)
- **GPIO**, when `io[25]=1`:
  - inputs: token on `io[13:8]`, start pulse on `io[14]`, sequence-reset pulse on `io[15]`, and (sampler builds
    only) temperature tq / 4 on `io[29:26]`, which are pulled down, so the default is greedy
  - outputs: next token on `io[21:16]`, `busy` on `io[22]`, and `io[23]`, which toggles once per token
- VMEM is in SRAM macros with registered read data, so each unit step takes three clocks (see `../README.md`).
  A token takes about 69k clocks (64-token mean), roughly **362 tokens/s at 25 MHz** (f_max ≈ 28 MHz, set by the
  vec-LUT path; see `../sky130/constraint.sdc`). `busy` is high from the clock after a command until it is done, so
  poll it before the next command. MOS-NanoH has a 64-symbol character vocabulary
  (`experiments/nano/vocab.json`).

Minimal firmware loop (Caravel C):
```c
#define MOS ((volatile uint32_t*)0x30000000)
MOS[1] = 1;                                   // new sequence
for (char *p = prompt; *p; p++) { MOS[0] = idx(*p); while (MOS[2] & 1); }
for (int i = 0; i < n; i++) { int t = MOS[3]; putchar(vocab[t]); MOS[0] = t; while (MOS[2] & 1); }
```

## Steps to tape out (done by you: these need accounts, money and network access)
1. Create a project from `chipfoundry/caravel_user_project` (or the current ChipFoundry template). Follow their
   `make setup` to install the PDK (`sky130A`), LibreLane and caravel.
2. Copy `rtl/chip/*.sv`, `build/nano/rtl/gen/*` and `mos_caravel_core.sv` into `verilog/rtl/`. Replace
   `user_project_wrapper.v` with the one here.
3. Harden `mos_caravel_core` as a macro, then the wrapper:
   - **Recommended:** use their LibreLane configs (`openlane/mos_caravel_core/config.json`) with the same die size,
     clock and density as `../sky130/config.mk`. That way the macro gets Caravel's power-pin conventions
     (`vccd1`/`vssd1`).
   - **Alternative:** the ORFS run in `../sky130/` produces a real SKY130 GDS/LEF of the same design. It is a
     physical-feasibility and timing reference, not the submission artifact.
4. Run `make precheck` (DRC/LVS/XOR, done by the ChipFoundry tools) and the gate-level simulation.
   `rtl/chip/sim_chip.py` vectors can be replayed through the Caravel testbench.
5. Submit to a ChipFoundry shuttle. Recent public reporting puts a full Caravel slot at ~$15k for 100 chips. Tiny
   Tapeout tiles are far too small for this design (it needs a full user area).
