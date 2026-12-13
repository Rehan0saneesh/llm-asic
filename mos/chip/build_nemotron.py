"""
Nemotron 3 Nano 30B-A3B on the generic MoS chip: calibrate (layer-streamed float reference), compile into a chip
Image whose weight tensors are the already-verified ROM image on the SD card (mos/compile_model.py, g64 format),
and run the bit-exact golden chip on real tokens against the float model.

  .venv/bin/python -m mos.chip.build_nemotron CKPT ROM OUT [--tokens 32] [--eval 16] [--kv 4096]
Writes OUT/image.pkl (LazyTensors pointing into ROM), OUT/calib.json, OUT/report.json.
"""
from __future__ import annotations

import argparse
import gc
import json
import math
import os
import pickle
import sys
import time

import numpy as np

from mos.chip import isa
from mos.chip.compile_chip import Compiler
from mos.chip.fpref import Arch, State, Taps, Weights, _attn, _mamba, rmsnorm
from mos.rom_image import load_manifest, read_gscale, read_tensor

ROM_ROLES = {"in_proj", "out_proj", "q", "k", "v", "o", "up", "down", "s_up", "s_down", "lm_head", "embed"}
_MAN = {}


def manifest(rom):
    if rom not in _MAN:
        _MAN[rom] = load_manifest(rom)
    return _MAN[rom]


class RomProxy:
    def __init__(self, name, shape):
        self.name, self.shape = name, tuple(shape)


class LazyTensor:
    """A chip tensor whose int4 q / uint8 k live in the ROM image on disk."""

    def __init__(self, name, rom, rom_name, shape, m, sh):
        self.name, self.rom, self.rom_name, self._shape, self.m, self.sh = name, rom, rom_name, tuple(shape), m, sh

    @property
    def shape(self):
        return self._shape

    def rows(self, r0, r1):
        man = manifest(self.rom)
        q, _ = read_tensor(self.rom, self.rom_name, man, slice(r0, r1))
        k = read_gscale(self.rom, self.rom_name, man, slice(r0, r1))
        return q, k


def qmul_vec(f):
    f = np.asarray(f, dtype=np.float64)
    ok = np.isfinite(f) & (f > 0)
    fs = np.where(ok, f, 1.0)
    sh = np.clip(np.floor(14 - np.log2(fs)), 0, 63).astype(np.int64)
    m = np.round(fs * np.exp2(sh)).astype(np.int64)
    assert (m < 65536).all()
    return np.where(ok, m, 0), np.where(ok, sh, 0)


class NemoCompiler(Compiler):
    def __init__(self, *a, rom=None, **k):
        super().__init__(*a, **k)
        self.rom = rom

    def _scales(self, rom_name):
        t = manifest(self.rom)["tensors"][rom_name]
        with open(os.path.join(self.rom, "rom", f"die{t['die']}.scales"), "rb") as f:
            f.seek(t["scale_offset"])
            return np.frombuffer(f.read(4 * t["shape"][0]), dtype="<f4").astype(np.float64)

    def tensor(self, name, w, s_x, s_y_rows):
        if not isinstance(w, RomProxy):
            return super().tensor(name, w, s_x, s_y_rows)
        m, sh = qmul_vec(self._scales(w.name) * s_x / np.asarray(s_y_rows, dtype=np.float64))
        self.img.tensors.append(LazyTensor(name, self.rom, w.name, w.shape, m, sh))
        self.err[name] = manifest(self.rom)["tensors"][w.name].get("rel_rms_err")
        return len(self.img.tensors) - 1

    def embed_tensor(self, emb, s_R):
        m, sh = qmul_vec(self._scales(emb.name) / s_R)
        self.img.tensors.append(LazyTensor("embed", self.rom, emb.name, emb.shape, m, sh))
        return len(self.img.tensors) - 1


class ProxyWeights(Weights):
    def __init__(self, base: Weights, rom):
        self.b, self.rom = base, rom
        self.names, self.pre = base.names, base.pre

    def drop(self):
        self.b.drop()

    def __call__(self, l, role, e=None):
        if role in ROM_ROLES:
            n = self.b.name(l, role, e)
            return RomProxy(n, manifest(self.rom)["tensors"][n]["shape"])
        return self.b(l, role, e)


def ckpt_reader(ck):
    from safetensors import safe_open
    idx = json.load(open(os.path.join(ck, "model.safetensors.index.json")))["weight_map"]
    hs = {}

    def h(n):
        f = idx[n]
        if f not in hs:
            hs[f] = safe_open(os.path.join(ck, f), framework="pt")
        return hs[f]

    def get(n):
        return h(n).get_tensor(n).float().numpy()

    def rows(n, r):
        return h(n).get_slice(n)[r].float().numpy()

    return idx, get, rows


def calibrate(A, W, rows, toks, tap):
    """All tokens through layer l before loading layer l+1. Returns fp argmax per position."""
    T = len(toks)
    emb_name = W.name(None, "embed")
    h = np.stack([rows(emb_name, slice(t, t + 1))[0] for t in toks]).astype(np.float64)
    for t in range(T):
        tap("resid", h[t])
    st = State()
    for l, typ in enumerate(A.pattern):
        t0 = time.time()
        for t in range(T):
            tap(f"R{l}", h[t])
        g = W(l, "norm")
        xs = [tap(f"L{l}.xn", rmsnorm(h[t], g, A.eps)) for t in range(T)]
        if typ == "M":
            for t in range(T):
                h[t] += _mamba(A, W, st, l, xs[t], tap)
        elif typ == "*":
            for t in range(T):
                h[t] += _attn(A, W, st, l, xs[t], tap)
        else:
            h += _moe_batched(A, W, l, np.stack(xs), tap)
        for t in range(T):
            tap("resid", h[t])
        W.drop(); gc.collect()
        print(f"  calib layer {l} {typ} {time.time()-t0:.0f}s", flush=True)
    for t in range(T):
        tap(f"R{len(A.pattern)}", h[t])
    g = W(None, "norm_f")
    xf = np.stack([tap("xf", rmsnorm(h[t], g, A.eps)) for t in range(T)])
    lm = W.name(None, "lm_head")
    best = np.full(T, -np.inf); arg = np.zeros(T, dtype=np.int64)
    for r0 in range(0, A.vocab, 16384):
        w = rows(lm, slice(r0, r0 + 16384)).astype(np.float64)
        lg = xf @ w.T
        for t in range(T):
            tap("logits", lg[t])
        mx = lg.max(axis=1); am = lg.argmax(axis=1) + r0
        upd = mx > best
        best[upd], arg[upd] = mx[upd], am[upd]
    return arg


def _moe_batched(A, W, l, X, tap):
    """fpref._moe for a batch of tokens, loading each expert once (same taps, same math)."""
    T = len(X)
    lg = X @ W(l, "router").T
    for t in range(T):
        tap(f"L{l}.rlogit", lg[t])
    sc = 1.0 / (1.0 + np.exp(-lg))
    cb = W(l, "cbias")
    tap(f"L{l}.cbias", cb)
    out = np.zeros_like(X)
    route = {}
    for t in range(T):
        c = sc[t] + cb
        idx = []
        for _ in range(A.topk):
            i = int(np.argmax(c)); idx.append(i); c[i] = -np.inf
        w = sc[t, idx]
        if A.norm_topk:
            w = w / (w.sum() + 1e-20)
        w = tap(f"L{l}.w", w * A.routed_scale)
        if tap.vals is not None:
            tap.vals[f"L{l}.idx"] = np.array(idx)
        for j, e in enumerate(idx):
            route.setdefault(e, []).append((t, w[j]))
    for e in sorted(route):
        up, dn = W(l, "up", e), W(l, "down", e)
        for t, wj in route[e]:
            u = tap(f"L{l}.e{e}.up", up @ X[t])
            r = tap(f"L{l}.relu2", np.maximum(u, 0) ** 2)
            out[t] += dn @ tap(f"L{l}.rw", r * wj)
        for n in (W.name(l, "up", e), W.name(l, "down", e)):
            W._cache.pop(n, None)
    su, sd = W(l, "s_up"), W(l, "s_down")
    for t in range(T):
        u = tap(f"L{l}.s_up", su @ X[t])
        r = tap(f"L{l}.s_relu2", np.maximum(u, 0) ** 2)
        out[t] += sd @ r
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt"); ap.add_argument("rom"); ap.add_argument("out")
    ap.add_argument("--tokens", type=int, default=32)
    ap.add_argument("--eval", type=int, default=16)
    ap.add_argument("--kv", type=int, default=4096)
    ap.add_argument("--lanes", type=int, default=64)
    ap.add_argument("--skip-calib", action="store_true", help="reuse OUT/calib.json")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    from transformers import AutoConfig, AutoTokenizer
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "experiments"))
    from calibrate_nemotron import TEXT
    cfg = AutoConfig.from_pretrained(a.ckpt)
    A = Arch.from_hf(cfg, a.kv)
    tok = AutoTokenizer.from_pretrained(a.ckpt)
    ids = [int(i) for i in tok(TEXT).input_ids[: a.tokens]]
    idx, get, rows = ckpt_reader(a.ckpt)
    W = Weights(get, idx.keys())
    cpath = os.path.join(a.out, "calib.json")
    if a.skip_calib:
        c = json.load(open(cpath)); amax, fp_arg = c["amax"], c["fp_argmax"]
    else:
        tap = Taps(); t0 = time.time()
        fp_arg = calibrate(A, W, rows, ids, tap).tolist()
        amax = tap.amax
        json.dump(dict(tokens=ids, amax=amax, fp_argmax=fp_arg, seconds=time.time() - t0), open(cpath, "w"))
        print(f"calibration: {len(ids)} tokens, {len(amax)} taps, {time.time()-t0:.0f}s")
    t0 = time.time()
    comp = NemoCompiler(A, ProxyWeights(W, a.rom), amax, lanes=a.lanes, gs=64, rom=a.rom, act16=True,
                        resid_per_layer=True)
    img = comp.compile()
    print(f"compiled in {time.time()-t0:.0f}s: {len(img.tensors)} tensors, {len(img.luts)} LUTs, "
          f"{len(img.crom)} CROM words, {len(img.prog)} instructions, VMEM {img.vmem_words} words "
          f"({img.r8} x16 + {img.vmem_words - img.r8} x8)")
    pickle.dump(img, open(os.path.join(a.out, "image.pkl"), "wb"))
    if a.eval == 0:
        return

    chip = isa.Chip(img, topk_max=A.topk)
    chip.reset()
    LG = img.meta["vmap"]["logits"][0]
    res = []
    t0 = time.time()
    for i in range(min(a.eval, len(ids))):
        t1 = time.time()
        out = chip.step(ids[i])
        res.append(dict(pos=i, tok=ids[i], chip=out, fp=fp_arg[i],
                        nxt=ids[i + 1] if i + 1 < len(ids) else None, s=round(time.time() - t1, 1)))
        print(f"  token {i}: chip {out} fp {fp_arg[i]} next {res[-1]['nxt']} ({res[-1]['s']}s)", flush=True)
    n = len(res)
    rep = dict(tokens=n, top1_agree=sum(r["chip"] == r["fp"] for r in res) / n,
               chip_acc=sum(r["chip"] == r["nxt"] for r in res if r["nxt"] is not None) / max(1, n - 1),
               fp_acc=sum(r["fp"] == r["nxt"] for r in res if r["nxt"] is not None) / max(1, n - 1),
               per_token=res, golden_s=time.time() - t0,
               decoded=dict(prompt=tok.decode(ids[:n]), chip=tok.decode([r["chip"] for r in res]),
                            fp=tok.decode([r["fp"] for r in res])))
    json.dump(rep, open(os.path.join(a.out, "report.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in rep.items() if k != "per_token"}, indent=1))


if __name__ == "__main__":
    main()
