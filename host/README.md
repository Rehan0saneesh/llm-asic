# Using the chip from a computer over USB-C

The MOS-NanoH chip (SKY130, Caravel) plus a Raspberry Pi RP2040 make a small USB-C device: plug it in, the
computer sees a serial port, and `host/mos_host.py` sends a prompt and prints the chip's continuation.

**Scope, honestly.** The chip runs exactly one model, wired into its silicon: MOS-NanoH, a 98k-weight character
model (64-symbol vocabulary) trained on software documentation and licence text. It continues text in that style
at ~181 characters/s at 12.5 MHz, a clock every part meets, or ~362/s at 25 MHz on typical parts
(slow-corner silicon tops out near 14.5 MHz, `rtl/chip/sky130/corners.tcl`). It cannot load other models: the weights *are* the logic. A device running useful
local LLMs is the large-model version of this architecture (docs/NEMOTRON-ON-MOS.md: ~16 GB of mask ROM over
several dies), which needs a foundry partner.

```
 PC ──USB-C (CDC serial, host/PROTOCOL.md)──► RP2040 bridge ──GPIO (3.3 V)──► MOS-NanoH chip (Caravel, GPIO mode)
                                              firmware/rp2040                 rtl/chip/caravel/mos_caravel_core.sv
```

## Pieces
| Path | What |
|---|---|
| `host/PROTOCOL.md` | the byte protocol (identify, reset, feed, generate) |
| `host/mos_host.py` | host tool: `--backend serial` (the device) or `--backend golden` (bit-exact model, no hardware) |
| `host/fake_device.py` | the protocol on a pseudo-terminal, backed by the golden model |
| `firmware/rp2040/` | USB-C bridge firmware (Pico SDK; wiring table at the top of `mos_bridge.c`) |
| `firmware/rp2040/cosim/` | co-simulation: the unchanged bridge firmware driving the chip RTL in Verilator |
| `firmware/caravel/mos_fw.c` | alternative without the RP2040: Caravel's own RISC-V core serves the protocol on its UART |
| `rtl/chip/caravel/user_defines.v` | Caravel pad defaults so GPIO mode works without management firmware |

## Run it
```
.venv/bin/python host/mos_host.py --backend golden --prompt "permission is hereby granted, " -n 200   # no hardware
.venv/bin/python host/mos_host.py --backend serial --port /dev/ttyACM0 -i                            # the device
```
Windows: install pyserial and pass `--port COM5`.

Sampling: `-t 0.5` sets the temperature (protocol command `T`, steps of 0.25 up to 3.75; default 0 = greedy). The
chip samples on-die (Gumbel-max, `isa.add_sampler`) only if its image was built with the sampler, which the current
layout is not; the golden backend takes `--sampler` to model it:
`.venv/bin/python host/mos_host.py --backend golden --sampler -t 0.5 --prompt "the software is "`.

## Build the firmware
- RP2040: `export PICO_SDK_PATH=<pico-sdk>; cd firmware/rp2040 && mkdir build && cd build && cmake .. && make`
  → `mos_bridge.uf2`; hold BOOTSEL, plug in, copy the file. Built here with xPack arm-none-eabi-gcc 15.2 and
  the current pico-sdk (46 KB).
- Caravel: inside caravel_user_project with its RISC-V toolchain (`-march=rv32i_zicsr -mabi=ilp32`,
  crt0_vex.S, sections.lds); compiles here against caravel_mgmt_soc_litex to 1.4 KB.

## Verified (no silicon yet)
| Check | Result |
|---|---|
| host tool ⇄ fake device (pseudo-terminal) vs golden | byte-identical, 330 tokens incl. the 255-token G chunking |
| host tool ⇄ **RP2040 firmware ⇄ chip RTL** (co-simulation, `firmware/rp2040/cosim/run_cosim.sh`) | **byte-identical to golden**, 90 tokens |
| chip RTL vs golden (sim_chip.py), Caravel core over Wishbone + GPIO | bit-exact, 64/64 |
| temperature sampling (`-t`, sampler image): RTL flop + SRAM, Caravel core, co-simulation at T = 1.5 | bit-exact / byte-identical |
| routed gate-level netlist (official SKY130 cell models, PDK SRAM model) | token matches (`rtl/chip/sky130/gls/run_gls.sh`) |

## Board (to be made: needs a PCB and the fabricated chip)
RP2040 (or a Raspberry Pi Pico) + the packaged Caravel chip, USB-C receptacle with 5.1 kΩ CC pull-downs, 3.3 V and
1.8 V regulators (Caravel: vddio 3.3 V, vccd 1.8 V), the chip clock from RP2040 GP21 (12.5 MHz default, 25 MHz for typical parts) or a local oscillator.
Power is small (~20 mW chip estimate), well within USB bus power.
