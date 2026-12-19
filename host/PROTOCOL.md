# MOS-NanoH device protocol (host ⇄ device, byte stream)

One protocol for every way of reaching the chip:
- **USB-C bridge** (`firmware/rp2040/`): the host sees a USB CDC serial port; the RP2040 drives the chip's GPIO mode.
- **Caravel UART** (`firmware/caravel/`): the chip's own RISC-V management core talks to the chip over Wishbone and
  to the host over its UART (mprj_io[6] TX, io[5] RX), e.g. through a USB-UART cable.
- **Simulation** (`host/fake_device.py`): the bit-exact golden model behind a pseudo-terminal, for testing today.

Tokens are vocabulary indices 0..63 (`experiments/nano/vocab.json`, one character each), sent as single bytes.
The host does all text ⇄ token conversion.

| Command (host → device) | Bytes | Reply (device → host) |
|---|---|---|
| Identify | `'I'` | ASCII line ending in `\n`, e.g. `MOS-NanoH s98k proto 1 vocab 64` |
| Reset | `'R'` | `'K'` after the sequence reset finished (clears SSM states, conv history, KV cache, position) |
| Feed | `'F'`, token | the next token predicted after it (1 byte) |
| Generate | `'G'`, n (1..255), token | n bytes: feed token, then feed each output back, streaming every output |
| Temperature | `'T'`, tq (0..255) | `'K'`. Sampling temperature T = tq / 16 for the following tokens; 0 = greedy argmax (the default after power-up). The USB-C bridge carries tq / 4 on 4 pins, so the host sends multiples of 4 (T in steps of 0.25, up to 3.75). A chip image built without the sampler ignores it. |
| anything else | | `'?'` |

Sampling is Gumbel-max on chip (`isa.add_sampler`): each logit gets T × Gumbel noise from a 256-entry table indexed by
a 16-bit LFSR, and the largest wins; the LFSR restarts at the sequence reset, so a given (prompt, T) always produces the
same text.

Prompt + continuation: `R`, then `F` for every prompt token but the last, then `G n last` (n new tokens).
Throughput: the chip produces ~181 tokens/s at 12.5 MHz (all corners) or ~362 at 25 MHz (typical parts); `G` streams at that rate, `F` adds one USB round trip per token.
The device must not be sent a new command until the reply to the previous one has arrived.
