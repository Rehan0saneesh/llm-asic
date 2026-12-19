#!/usr/bin/env python3
"""Pinned KV "sink" slots on the MOS-NanoH chip (Compaction Engine, simplest policy: sinks + recent window).

The chip's attention keeps a 32-slot KV ring (no positional encoding). Past 32 tokens the oldest slot is overwritten.
With kv_sinks = S, slots 0..S-1 (the first S tokens of the sequence) are never overwritten and the ring runs over the
remaining 32 - S slots (isa.Chip._attn). This measures the chip's teacher-forced loss on long validation text by
position, for several S, with the bit-exact golden model.

  .venv/bin/python experiments/nano/kv_sinks.py --chars 512 --segs 6 --sinks 0,1,2,4,8
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import pickle
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from mos.chip import isa  # noqa: E402

BUCKETS = [(0, 32), (32, 128), (128, 512), (512, 1 << 30)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=os.path.join(ROOT, "build", "nano", "image.pkl"))
    ap.add_argument("--chars", type=int, default=512, help="segment length")
    ap.add_argument("--segs", type=int, default=6)
    ap.add_argument("--sinks", default="0,1,2,4,8")
    ap.add_argument("--out", default=os.path.join(ROOT, "experiments", "nano", "results_kv_sinks.json"))
    a = ap.parse_args()
    img0 = pickle.load(open(a.image, "rb"))
    va = np.load(os.path.join(ROOT, "experiments", "nano", "corpus.val.npy"))
    rng = np.random.default_rng(7)
    segs = [va[i:i + a.chars + 1] for i in rng.integers(0, len(va) - a.chars - 1, a.segs)]
    s_lg = img0.meta["scales"]["logits"]
    LG = img0.meta["vmap"]["logits"][0]
    V = len(json.load(open(os.path.join(ROOT, "experiments", "nano", "vocab.json")))["vocab"])
    res = {}
    for S in [int(x) for x in a.sinks.split(",")]:
        img = copy.copy(img0); img.meta = dict(img0.meta, kv_sinks=S)
        chip = isa.Chip(img, topk_max=8)
        nll = {b: [0.0, 0, 0] for b in BUCKETS}            # sum nll, n, correct
        t0 = time.time()
        for s in segs:
            chip.reset()
            for i in range(len(s) - 1):
                tok = chip.step(int(s[i]))
                z = chip.vm[LG:LG + V] * s_lg
                z = z - z.max()
                y = int(s[i + 1])
                b = next(b for b in BUCKETS if b[0] <= i < b[1])
                nll[b][0] += float(np.log(np.exp(z).sum()) - z[y]); nll[b][1] += 1; nll[b][2] += int(tok == y)
        tot = sum(v[0] for v in nll.values()) / sum(v[1] for v in nll.values())
        res[S] = dict(loss=tot, **{f"loss_{b[0]}_{min(b[1], a.chars)}": v[0] / v[1] for b, v in nll.items() if v[1]},
                      **{f"acc_{b[0]}_{min(b[1], a.chars)}": v[2] / v[1] for b, v in nll.items() if v[1]})
        print(f"sinks {S}: " + " ".join(f"{k} {v:.4f}" for k, v in res[S].items()) + f"  ({time.time()-t0:.0f}s)",
              flush=True)
    json.dump(dict(chars=a.chars, segs=a.segs, results=res), open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
