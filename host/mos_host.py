#!/usr/bin/env python3
"""
Host tool for the MOS-NanoH chip: type a prompt, get the chip's continuation.

  python host/mos_host.py --backend serial --port /dev/ttyACM0 --prompt "the software is provided " -n 200
  python host/mos_host.py --backend golden --prompt "the software is provided "      # bit-exact model, no hardware
  python host/mos_host.py --backend serial --port /dev/ttyACM0 -i                    # interactive
  python host/mos_host.py --backend golden --sampler -t 0.5 --prompt "the "        # sampled at temperature 0.5

Backends: `serial` speaks host/PROTOCOL.md to the USB-C bridge (firmware/rp2040), the Caravel UART firmware
(firmware/caravel) or host/fake_device.py; `golden` runs mos/chip/isa.py (bit-exact with the RTL) on the chip image.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VOCAB = json.load(open(os.path.join(ROOT, "experiments", "nano", "vocab.json")))["vocab"]


def encode(text: str) -> list[int]:
    out = []
    for ch in text.lower():
        if ch in VOCAB:
            out.append(VOCAB.index(ch))
        elif ch == "\t":
            out.append(VOCAB.index(" "))
    return out


def decode(toks) -> str:
    return "".join(VOCAB[t] for t in toks)


class Golden:
    """The bit-exact golden model (mos/chip/isa.py) of the chip image."""
    def __init__(self, image: str, sampler: bool = False):
        import pickle
        sys.path.insert(0, ROOT)
        from mos.chip import isa
        img = pickle.load(open(image, "rb"))
        if sampler and "sampler" not in img.meta:
            isa.add_sampler(img)
        self.chip = isa.Chip(img, topk_max=8)

    def temp(self, tq: int):
        self.chip.temp = tq

    def ident(self) -> str:
        return "MOS-NanoH s98k proto 1 vocab 64 (golden model)"

    def reset(self):
        self.chip.reset()

    def feed(self, tok: int) -> int:
        return int(self.chip.step(tok))

    def gen(self, tok: int, n: int):
        for _ in range(n):
            tok = self.feed(tok)
            yield tok


class Serial:
    """host/PROTOCOL.md over a serial port (USB CDC or UART). Uses pyserial if installed, else raw termios (POSIX)."""
    def __init__(self, port: str, baud: int = 115200, timeout: float = 5.0):
        self.timeout = timeout
        try:
            import serial
            self.s = serial.Serial(port, baud, timeout=timeout)
            self._rd = self.s.read
            self._wr = self.s.write
        except ImportError:
            import termios
            import tty
            self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY)
            tty.setraw(self.fd)
            at = termios.tcgetattr(self.fd)
            sp = getattr(termios, f"B{baud}", termios.B115200)
            at[4] = at[5] = sp
            termios.tcsetattr(self.fd, termios.TCSANOW, at)
            self._wr = lambda b: os.write(self.fd, b)
            self._rd = self._read_posix

    def _read_posix(self, n: int) -> bytes:
        import select
        out = b""
        end = time.time() + self.timeout
        while len(out) < n:
            r, _, _ = select.select([self.fd], [], [], max(0.0, end - time.time()))
            if not r:
                break
            out += os.read(self.fd, n - len(out))
        return out

    def _read(self, n: int) -> bytes:
        b = self._rd(n)
        if len(b) != n:
            raise TimeoutError(f"device sent {len(b)} of {n} bytes")
        return b

    def ident(self) -> str:
        self._wr(b"I")
        line = b""
        while not line.endswith(b"\n"):
            line += self._read(1)
        return line.decode().strip()

    def reset(self):
        self._wr(b"R")
        if self._read(1) != b"K":
            raise RuntimeError("bad reset reply")

    def temp(self, tq: int):
        self._wr(bytes([ord("T"), tq]))
        if self._read(1) != b"K":
            raise RuntimeError("bad temperature reply (firmware without the T command?)")

    def feed(self, tok: int) -> int:
        self._wr(bytes([ord("F"), tok]))
        return self._read(1)[0]

    def gen(self, tok: int, n: int):
        while n > 0:
            k = min(n, 255)
            self._wr(bytes([ord("G"), k, tok]))
            for _ in range(k):
                tok = self._read(1)[0]
                yield tok
            n -= k


def complete(dev, prompt: str, n: int, out=sys.stdout) -> str:
    toks = encode(prompt)
    if not toks:
        raise SystemExit("prompt has no characters in the 64-symbol vocabulary")
    for t in toks[:-1]:
        dev.feed(t)
    text = []
    for t in dev.gen(toks[-1], n):
        c = VOCAB[t]
        text.append(c)
        out.write(c)
        out.flush()
    return "".join(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", choices=["serial", "golden"], default="serial")
    ap.add_argument("--port", default="/dev/ttyACM0")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--image", default=os.path.join(ROOT, "build", "nano", "image.pkl"))
    ap.add_argument("--prompt", default="the software is provided ")
    ap.add_argument("-n", type=int, default=200, help="characters to generate")
    ap.add_argument("-i", "--interactive", action="store_true", help="read prompts from stdin (one per line)")
    ap.add_argument("--keep", action="store_true", help="interactive: keep the context between prompts")
    ap.add_argument("-t", "--temperature", type=float, default=0.0,
                    help="sampling temperature (0 = greedy; steps of 0.25 up to 3.75; needs a chip with the sampler)")
    ap.add_argument("--sampler", action="store_true", help="golden backend: add the sampler to the image")
    a = ap.parse_args()
    dev = Golden(a.image, a.sampler) if a.backend == "golden" else Serial(a.port, a.baud)
    print(f"[{dev.ident()}]", file=sys.stderr)
    tq = 4 * int(round(min(max(a.temperature, 0.0), 3.75) * 4))
    if tq:
        dev.temp(tq)
    dev.reset()
    if not a.interactive:
        t0 = time.time()
        sys.stdout.write(a.prompt)
        complete(dev, a.prompt, a.n)
        dt = time.time() - t0
        print(f"\n[{len(encode(a.prompt)) + a.n} tokens in {dt:.2f} s]", file=sys.stderr)
        return
    for line in sys.stdin:
        if not a.keep:
            dev.reset()
        complete(dev, line.rstrip("\n") + " ", a.n)
        print()


if __name__ == "__main__":
    main()
