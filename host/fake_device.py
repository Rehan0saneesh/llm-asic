#!/usr/bin/env python3
"""
A software stand-in for the chip + bridge: serves host/PROTOCOL.md on a pseudo-terminal, backed by the bit-exact
golden model. Prints the port path; point mos_host.py --backend serial --port <path> at it.
  python host/fake_device.py [--image build/nano/image.pkl]
"""
from __future__ import annotations

import argparse
import os
import pty
import sys
import tty

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mos_host import ROOT, Golden  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=os.path.join(ROOT, "build", "nano", "image.pkl"))
    ap.add_argument("--sampler", action="store_true", help="the image with the on-chip sampler (T command)")
    a = ap.parse_args()
    dev = Golden(a.image, a.sampler)
    master, slave = pty.openpty()
    tty.setraw(slave)
    print(os.ttyname(slave), flush=True)

    def rd(n=1):
        b = b""
        while len(b) < n:
            b += os.read(master, n - len(b))
        return b

    while True:
        c = rd()
        if c == b"I":
            os.write(master, b"MOS-NanoH s98k proto 1 vocab 64 (fake device)\n")
        elif c == b"R":
            dev.reset(); os.write(master, b"K")
        elif c == b"T":
            dev.temp(rd()[0]); os.write(master, b"K")
        elif c == b"F":
            os.write(master, bytes([dev.feed(rd()[0])]))
        elif c == b"G":
            n, t = rd(2)
            for t in dev.gen(t, n):
                os.write(master, bytes([t]))
        else:
            os.write(master, b"?")


if __name__ == "__main__":
    main()
