# MoS full-chip RTL

This is a complete, synthesizable model-on-silicon chip. It runs a NemotronH-architecture LLM (Mamba-2 + MoE +
attention, as in Nemotron 3 Nano) one token at a time. All weights and constants are hardwired.

The same RTL is used two ways:

| Build | Model | ROMs | Use |
|---|---|---|---|
| `gen_chip.py` (case-statement ROMs; weight ROM in banks) | MOS-NanoH s98k, 97,280 weights | standard-cell logic | **SKY130 tapeout** (`sky130/`, `caravel/`) |
| `gen_chip_dpi.py` (behavioral ROM macros) | Nemotron 3 Nano 30B-A3B, 31.6 B weights | DPI model reading the SD-card ROM image | simulation / foundry hand-off (any node) |

The spec is `mos/chip/isa.py`: the golden executor that every RTL result is compared against, bit for bit.

## Architecture
```
            +-------------------- mos_chip ---------------------------------------------+
 tok_in --> | sequencer: PC -> mos_prog (microcode ROM) -> one unit at a time            |
 start ---> |                                                                            |
            |  mos_matvec  L int4 lanes, group-k (8-bit per GS columns), per-row M/SH    |---> mos_wrom / mos_krom /
            |  mos_vec     NORM (rsqrt LUT) / LUT (plain or interpolated) / EWMUL / ARGMAX |     mos_rqrom / mos_tdesc
            |  mos_conv    Mamba-2 depthwise conv1d (k=4), per-channel requant          |---> mos_lrom (tables)
            |  mos_ssm     Mamba-2 state update + output + D skip                       |---> mos_crom (constants)
            |  mos_attn    GQA attention, sliding-window KV, exp/reciprocal LUTs        |
            |  mos_router  sigmoid top-k router with correction bias + renormalisation  |
            |                                                                            |
            |  VMEM: 16-bit words [0, R8) + 8-bit words [R8, VM_WORDS) (only RAM)       |
            +----------------------------------------------------------------------------+
 tok_out <-- argmax(logits)   done / busy / pos
```
- **One pass of the microcode is one token.** `END` increments the position. `seq_reset` clears VMEM: the SSM
  states, the conv history and the KV cache.
- **Weights** are INT4. Every GS columns of a row have a UINT8 multiplier `k`, and every row has a requant `M`/`SH`
  (16-bit + 6-bit). Each matvec step reads one ROM word of L nibbles (L rows of one column), so L MACs share one
  activation read per cycle.
- **Activations** are static-scale fixed point. Mode A8 uses int8 into matvecs and LUT-indexed nonlinearities. Mode
  A16 uses int16 everywhere, with 257-knot interpolated tables. The compiler (`mos/chip/compile_chip.py`) picks the
  mode; the hardware supports both (`XW` = matvec input width).
- **Residual**: int16. It has one scale per model, or **one scale per layer** with a rescale (`EWMUL`, `F_BONE`)
  between layers. Nemotron needs per-layer scales: its residual range runs from ~0.01 (embeddings) to ~1000
  (deep layers).

## Instruction set (`isa.py`; 16 x 32-bit fields per instruction)
| Op | Unit | Purpose |
|---|---|---|
| `MATVEC` | matvec | `y = requant(sum_g k_g sum_j q x)`. Flags: accumulate into the residual, int16 output, MoE indirection (`tid += eidx[slot]*stride`) |
| `EMBED` | matvec | one embedding row into the int16 residual |
| `NORM` | vec | (grouped) RMSNorm via a 256-entry rsqrt table and a per-channel gamma; int8/int16 output |
| `LUT` | vec | SiLU / relu^2 / ...: int8-indexed or int16-interpolated |
| `EWMUL` | vec | elementwise or scalar multiply + requant. Flags: relu (relu^2), b=1 (rescale) |
| `CONV` | conv | depthwise causal conv1d with history in VMEM |
| `SSM` | ssm | Mamba-2: per-head dt / exp(dt*A) tables, state update, `y = C.s + D x` |
| `ATTN` | attn | write K/V, two-pass softmax (max, then exp table + reciprocal table), `P.V` |
| `ROUTER` | router | sigmoid scores + correction bias, top-k, normalise x routed scaling, sets `eidx[]` |
| `ARGMAX` | vec | next token: argmax, or Gumbel-max sampling at temperature `temp` if the image has the sampler (`isa.add_sampler`, `sim_chip.py --sampler --temp tq`) |
| `END` | sequencer | position++ and done |

## Verification (`sim_chip.py`, Verilator 5)
`sim_chip.py IMAGE.pkl` regenerates `gen/`, builds the testbench and runs a token sequence. It checks three things
against `isa.Chip`:
1. the whole VMEM after **every instruction** of the first `--trace` tokens;
2. a VMEM checksum after every token;
3. every next-token output.

Results:
- MOS-NanoH A8 and A16 + per-layer residual: **bit-exact** over 64–96 tokens. That covers 2–3 wraps of the
  32-slot KV window and every unit and flag.
- `--dpi`: the same check with the large-model ROM macros (`dpi/mos_rom_dpi.cpp`).
- `--sram`: the same check with VMEM in SKY130 SRAM macros and registered read data (`VM_SRAM = 2`, the Caravel
  build): **bit-exact**, 3× the clocks of the flop build (s98k: 69.0k vs 23.0k clocks/token over 64 tokens).
  `--sram2` checks the 2-clock-step variant of the first routed layout (`VM_SRAM = 1`, 46.0k clocks/token).
  `caravel/run_tb_caravel.sh` then drives the Caravel core over Wishbone and GPIO and matches every token.
- `--pipe`: `mos_chip PIPE = 1`, extra pipeline registers on the longest unit paths (NORM output, LUT write, router
  score, sampled ARGMAX), **bit-exact**, +7.8% clocks/token. Not in the routed layout yet.
- `--sampler --temp tq`: Gumbel-max sampling at T = tq / 16 (`isa.add_sampler`), **bit-exact** in flop, SRAM and PIPE
  builds; `TEMP=tq caravel/run_tb_caravel.sh` checks the Wishbone TEMP register and the GPIO temperature pins.

## Weight-ROM banking (`gen_chip.py --wrom-bank-aw`, `$MOS_WROM_BANK_AW`, default 8)
`mos_wrom` is split by its high address bits into 2^N-word banks, one module each, plus an output mux. Same
function (bit-exact), ~7% more cells, but Yosys/ABC optimizes each bank separately and the placer can spread them.
A monolithic weight ROM synthesizes into one tightly shared random-logic cluster that SKY130 could not route
(see `docs/MOS-CHIP.md` §5); 256-word banks (N = 8) route, with cell padding 3 (the `sky130/config.mk` default; 0 DRC after detailed route). `0` gives the monolithic ROM.

## VMEM: flops or SRAM (`VM_SRAM`)
- `VM_SRAM = 0` (default; Nemotron simulation): VMEM is flops with a combinational read, one unit step per clock.
- `VM_SRAM = 1` (SKY130/Caravel): VMEM is OpenRAM macros (`sky130/mos_vmem_sram.sv`, byte-packed, 3 ×
  `sky130_sram_2kbyte_1rw1r_32x512_8` for MOS-NanoH s98k; the count follows VM_WORDS). SRAM reads are synchronous, so the sequencer and units run on
  `gclk` (clock gate `mos_icg`), which passes every second clock edge. In cycle A the SRAM latches the read address;
  in cycle B the data is valid, the units consume it, and the SRAM latches the write. Unit RTL is unchanged.
  Host pulses are held until the next `gclk` edge (and `busy` is high while one is held), and `done` is one clock
  wide. OpenRAM drives read data after the *falling* clock edge, so logic fed by it gets half a period: that path
  set the first layout's clock at 10 MHz.
- `VM_SRAM = 2` (current SKY130/Caravel build): as 1, but a unit step is three clocks A, B, C. The read data is
  registered at the end of B, so logic fed by it gets the whole of C (a full period), and unit-to-unit paths get
  three periods. 1.5× the clocks per token, but the clock can be ~2.5× faster (see `sky130/constraint.sdc`).
