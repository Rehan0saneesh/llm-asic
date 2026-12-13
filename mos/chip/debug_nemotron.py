"""Localise integer-vs-float divergence of the Nemotron chip image, layer by layer, for one token.
  .venv/bin/python -m mos.chip.debug_nemotron CKPT ROM OUT [token_index]"""
import json
import os
import sys

import numpy as np

from mos.chip import isa
from mos.chip.build_nemotron import NemoCompiler, ProxyWeights, calibrate, ckpt_reader
from mos.chip.fpref import Arch, Taps, Weights


def main():
    ck, rom, out = sys.argv[1:4]
    from transformers import AutoConfig
    A = Arch.from_hf(AutoConfig.from_pretrained(ck), 4096)
    c = json.load(open(os.path.join(out, "calib.json")))
    idx, get, rows = ckpt_reader(ck)
    W = Weights(get, idx.keys())
    img = NemoCompiler(A, ProxyWeights(W, rom), c["amax"], lanes=64, gs=64, rom=rom, act16=True,
                       resid_per_layer=True).compile()
    tok = c["tokens"][0]
    tap = Taps(); tap.vals = {}
    calibrate(A, W, rows, [tok], tap)                      # float values of every tap for this token
    S, V = img.meta["scales"], img.meta["vmap"]
    chip = isa.Chip(img, topk_max=A.topk); chip.reset(); chip.tok = tok
    lay = img.meta["inst_layer"]

    def cmp(name, region, n, scale, off=0):
        a = V[region][0] + off
        got = chip.vm[a:a + n] * scale
        ref = np.asarray(tap.vals[name]).reshape(-1)[:n]
        e = np.linalg.norm(got - ref) / max(np.linalg.norm(ref), 1e-30)
        print(f"    {name:14s} rel err {e:.4f}  |ref| {np.abs(ref).max():.4g}  |chip| {np.abs(got).max():.4g}",
              flush=True)
        return e

    force = "--force" in sys.argv
    started = set()
    for pc, ins in enumerate(img.prog):
        op, f = ins[0], ins[1:]
        l0 = lay[pc]
        if force and 0 <= l0 < len(A.pattern) and l0 not in started:
            # teacher forcing: overwrite the residual with the float residual entering layer l0
            started.add(l0)
            ref = np.asarray(tap.vals[f"R{l0}"]).reshape(-1)
            s = S[f"R{l0}"]
            chip.vm[V["resid"][0]:V["resid"][0] + A.d] = np.clip(np.round(ref / s), -32768, 32767).astype(np.int64)
            if pc > 0 and img.prog[pc][0] == isa.EWMUL and img.prog[pc][1] & isa.F_BONE:
                continue                                    # skip the rescale: residual is already at layer scale
        if op == isa.END:
            print("chip token", chip.tokout)
            break
        getattr(chip, "_" + isa.OPNAMES[op].lower())(f)
        l = lay[pc]
        if not (pc + 1 >= len(lay) or lay[pc + 1] != l) or not 0 <= l < len(A.pattern):
            continue
        t = A.pattern[l]
        e = cmp(f"R{l + 1}", "resid", A.d, S[f"R{l}"])
        print(f"L{l} {t}: residual after layer rel err {e:.4f}", flush=True)
        if l < 4 or e > 0.15:
            cmp(f"L{l}.xn", "xn", A.d, S[f"L{l}.xn"])
            if t == "M":
                di, gN = A.d_inner, A.m_groups * A.m_state
                for nm, reg, n, off in (("z", "proj", di, 0), ("conv_x", "conv", di, 0), ("xs", "silu", di, 0),
                                        ("B", "silu", gN, di), ("C", "silu", gN, di + gN), ("y", "y", di, 0),
                                        ("silu_z", "sz", di, 0), ("gated", "gated", di, 0), ("gn", "gn", di, 0)):
                    cmp(f"L{l}.{nm}", reg, n, S[f"L{l}.{nm}"], off)
            if t == "E":
                print("    experts chip", chip.eidx[:A.topk], "w", chip.vm[V["w"][0]:V["w"][0] + A.topk])
                print("    experts fp  ", list(tap.vals[f"L{l}.idx"]), "w", np.round(np.asarray(tap.vals[f"L{l}.w"]) /
                      S[f"L{l}.w_int"]).astype(int))
                cmp(f"L{l}.rlogit", "rlogit", A.n_exp, S[f"L{l}.rlogit"])
            if t == "*":
                cmp(f"L{l}.o", "o", A.a_heads * A.a_hdim, S[f"L{l}.o"])
            if e > 0.6 and not force:
                break


if __name__ == "__main__":
    main()
