"""
MOS-NanoH end to end in Python: calibrate (fpref) -> compile (compile_chip) -> run the bit-exact golden chip (isa)
and compare against the float model on held-out text.

  .venv/bin/python -m mos.chip.build_nano [--calib-chars 4096] [--eval-chars 2048] [--out build/nano]
Writes OUT/image.pkl (consumed by rtl/chip/gen_chip.py) and OUT/report.json.
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import sys
import time

import numpy as np

from mos.chip import isa
from mos.chip.compile_chip import Compiler
from mos.chip.fpref import Arch, State, Taps, Weights, step

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NANO = os.environ.get("MOS_NANO_DIR", os.path.join(ROOT, "experiments", "nano"))
CORPUS = os.path.join(ROOT, "experiments", "nano")          # corpus + vocab (shared by all model sizes)


def load_nano():
    sys.path.insert(0, os.path.join(ROOT, "experiments", "nano"))
    from nano_config import KV_WINDOW
    from safetensors.numpy import load_file
    from transformers.models.nemotron_h.configuration_nemotron_h import NemotronHConfig
    cfg = NemotronHConfig.from_pretrained(NANO)
    sd = load_file(os.path.join(NANO, "nano.safetensors"))
    return Arch.from_hf(cfg, KV_WINDOW), Weights(sd.__getitem__, sd.keys())


def segments(ids, n_chars, seg, seed):
    rng = np.random.default_rng(seed)
    out = []
    while sum(len(s) for s in out) < n_chars:
        i = int(rng.integers(0, len(ids) - seg - 1))
        out.append(ids[i:i + seg + 1])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--calib-chars", type=int, default=4096)
    ap.add_argument("--eval-chars", type=int, default=2048)
    ap.add_argument("--seg", type=int, default=128)
    ap.add_argument("--lanes", type=int, default=8)
    ap.add_argument("--gs", type=int, default=32)
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "nano"))
    ap.add_argument("--act16", action="store_true", help="int16 activations into every matvec")
    ap.add_argument("--resid-per-layer", action="store_true", help="per-layer residual scale + rescale op")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    A, W = load_nano()
    tr = np.load(os.path.join(CORPUS, "corpus.train.npy"))
    va = np.load(os.path.join(CORPUS, "corpus.val.npy"))
    vocab = json.load(open(os.path.join(CORPUS, "vocab.json")))["vocab"]

    t0 = time.time()
    taps = Taps()
    for s in segments(tr, a.calib_chars, a.seg, 0):
        st = State()
        for t in s[:-1]:
            step(A, W, st, int(t), taps)
    print(f"calibrated on {a.calib_chars} chars in {time.time()-t0:.0f}s, {len(taps.amax)} taps")

    img = Compiler(A, W, taps.amax, lanes=a.lanes, gs=a.gs, act16=a.act16,
                   resid_per_layer=a.resid_per_layer).compile()
    nW = sum(t.q.size for t in img.tensors)
    print(f"image: {len(img.tensors)} tensors, {nW} weights, {len(img.luts)} LUTs, {len(img.crom)} CROM words, "
          f"{len(img.prog)} instructions, VMEM {img.vmem_words} words ({img.r8} x16 + {img.vmem_words-img.r8} x8)")
    pickle.dump(img, open(os.path.join(a.out, "image.pkl"), "wb"))

    # evaluation: float model vs golden chip, teacher forced
    chip = isa.Chip(img)
    s_lg = img.meta["scales"]["logits"]
    LG = img.meta["vmap"]["logits"][0]
    res = dict(n=0, fp_acc=0, chip_acc=0, agree=0, fp_nll=0.0, chip_nll=0.0)
    t0 = time.time()
    for s in segments(va, a.eval_chars, a.seg, 1):
        st = State(); chip.reset()
        for i in range(len(s) - 1):
            lf = step(A, W, st, int(s[i]))
            tc = chip.step(int(s[i]))
            lc = chip.vm[LG:LG + A.vocab] * s_lg
            y = int(s[i + 1])
            tf = int(np.argmax(lf))
            for nm, lg in (("fp_nll", lf), ("chip_nll", lc)):
                z = lg - lg.max()
                res[nm] += float(np.log(np.exp(z).sum()) - z[y])
            res["fp_acc"] += tf == y; res["chip_acc"] += tc == y; res["agree"] += tc == tf; res["n"] += 1
    n = res["n"]
    rep = dict(chars=n, fp_loss=res["fp_nll"] / n, chip_loss=res["chip_nll"] / n, fp_acc=res["fp_acc"] / n,
               chip_acc=res["chip_acc"] / n, top1_agree=res["agree"] / n, eval_s=time.time() - t0,
               weights=nW, weight_err=img.meta["weight_err"])
    print(json.dumps({k: v for k, v in rep.items() if k != "weight_err"}, indent=1))

    # greedy generation sample from the chip
    prompt = "the software is provided "
    chip.reset()
    for c in prompt[:-1]:
        chip.step(vocab.index(c))
    t = vocab.index(prompt[-1]); gen = ""
    for _ in range(120):
        t = chip.step(t); gen += vocab[t]
    rep["sample_prompt"], rep["sample"] = prompt, gen
    print(repr(prompt + gen))
    json.dump(rep, open(os.path.join(a.out, "report.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
