"""
Which activation formats does Nemotron 3 Nano need on the MoS chip? Fake-quantizes every chip quantization point
(mos/chip/fpref.py taps) with static per-tensor scales, for several format configurations at once (weights are
loaded once per layer), and reports per-layer residual error and final top-1 agreement vs the float model.
  .venv/bin/python experiments/nemo_actquant.py CKPT [--tokens 8]
"""
import argparse, json, os, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mos.chip.fpref import Arch, State, Taps, Weights, _attn, _mamba, rmsnorm
from mos.chip.build_nemotron import ckpt_reader, _moe_batched
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from calibrate_nemotron import TEXT

B16 = {"resid", "state", "y", "gated", "logits"}                      # int16 on the chip as built
MATVEC_IN = {"xn", "gn", "o", "rw", "relu2", "s_relu2", "xf"}          # vectors that feed a matvec
LUT_IN = {"z", "xbc_x", "xbc_bc", "dt", "conv_x", "conv_b", "conv_c", "rlogit", "up", "s_up"}
# value: (bits(kind) -> int, residual mode) ; residual mode "global" = one int16 scale, "layer" = per-layer int16
# scale with a rescale between layers, "none" = not quantized
CONFIGS = {
    "a8_global_resid": (lambda k: 16 if k in B16 else 8, "global"),
    "a8_layer_resid": (lambda k: 16 if k in B16 else 8, "layer"),
    "a16mv_layer_resid": (lambda k: 16 if k in B16 | MATVEC_IN else 8, "layer"),
    "a16all_layer_resid": (lambda k: 16 if k != "w" else 8, "layer"),
    "a16all_no_resid": (lambda k: 16 if k != "w" else 8, "none"),
}

BASE = B16 | MATVEC_IN | {"up", "s_up"}                              # what the act16 compile mode already has
GROUPS = {"qkv": {"q", "k", "v"}, "ssm_in": {"xs", "B", "C"}, "conv": {"xbc_x", "xbc_bc", "conv_x", "conv_b",
          "conv_c"}, "gate": {"z", "silu_z"}, "dt": {"dt"}, "router": {"rlogit"}}
ATTRIB = {"base": (lambda k: 16 if k in BASE else 8, "layer")}
for gname, gset in GROUPS.items():
    ATTRIB["base+" + gname] = (lambda k, g=gset: 16 if k in BASE | g else 8, "layer")
ATTRIB["base+all_but_router_dt"] = (lambda k: 16 if k in BASE | set().union(*[v for n, v in GROUPS.items()
                                    if n not in ("router", "dt")]) else 8, "layer")


def kind(name):
    parts = name.split(".")
    return parts[-1]


class FQ(Taps):
    def __init__(self, amax, bits):
        super().__init__()
        self.ref, self.bits = amax, bits

    def __call__(self, name, x):
        k = kind(name)
        if k in ("dtv", "dx", "cbias", "score_range"):
            return x
        a = self.ref.get(name)
        if a is None and k == "up":
            a = max(v for n, v in self.ref.items() if n.startswith(name.split(".e")[0] + ".e") and n.endswith(".up"))
        if not a:
            return x
        q = (1 << (self.bits(k) - 1)) - 1
        s = a / q
        return np.clip(np.round(np.asarray(x) / s), -q - 1, q) * s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt")
    ap.add_argument("--tokens", type=int, default=8)
    ap.add_argument("--resid-amax", type=float, default=None)
    ap.add_argument("--suite", default="formats", choices=["formats", "attrib"])
    ap.add_argument("--layers", type=int, default=None, help="stop after N layers (no final top-1)")
    a = ap.parse_args()
    from transformers import AutoConfig, AutoTokenizer
    cfg = AutoConfig.from_pretrained(a.ckpt)
    A = Arch.from_hf(cfg, 4096)
    tok = AutoTokenizer.from_pretrained(a.ckpt)
    ids = [int(i) for i in tok(TEXT).input_ids[: a.tokens]]
    idx, get, rows = ckpt_reader(a.ckpt)
    W = Weights(get, idx.keys())
    T = len(ids)
    emb = np.stack([rows(W.name(None, "embed"), slice(t, t + 1))[0] for t in ids]).astype(np.float64)
    global CONFIGS
    if a.suite == "attrib":
        CONFIGS = ATTRIB
    names = ["fp"] + list(CONFIGS)
    H = {n: emb.copy() for n in names}
    ST = {n: State() for n in names}
    amax = {"resid": a.resid_amax or 0.0}
    amax_out = {}
    log = []
    for l, typ in enumerate(A.pattern):
        if a.layers is not None and l >= a.layers:
            json.dump(dict(per_layer=log, suite=a.suite), open(os.path.join(os.path.dirname(__file__),
                      f"results_nemo_actquant_{a.suite}.json"), "w"), indent=1)
            return
        t0 = time.time()
        g = W(l, "norm")
        h_in = H["fp"].copy()
        for n in names:
            h = H[n]
            if n == "fp":
                tap = Taps()
            else:
                bits, rmode = CONFIGS[n]
                tap = FQ(amax, bits)
                if rmode == "layer":
                    s_l = max(np.abs(h_in).max(), amax_out[l]) / 32767
                elif rmode == "global":
                    s_l = amax["resid"] / 32767
                if rmode != "none":
                    h[:] = np.clip(np.round(h / s_l), -32768, 32767) * s_l
            xs = [tap(f"L{l}.xn", rmsnorm(h[t], g, A.eps)) for t in range(T)]
            if typ == "M":
                out = np.stack([_mamba(A, W, ST[n], l, xs[t], tap) for t in range(T)])
            elif typ == "*":
                out = np.stack([_attn(A, W, ST[n], l, xs[t], tap) for t in range(T)])
            else:
                out = _moe_batched(A, W, l, np.stack(xs), tap)
            h += out
            if n == "fp":
                for k, v in tap.amax.items():
                    amax[k] = max(amax.get(k, 0.0), v)
                amax_out[l] = float(np.abs(h).max())
            elif rmode != "none":
                h[:] = np.clip(np.round(h / s_l), -32768, 32767) * s_l
        ref = H["fp"]
        err = {n: float(np.linalg.norm(H[n] - ref) / np.linalg.norm(ref)) for n in CONFIGS}
        log.append(dict(layer=l, typ=typ, **err))
        print(f"L{l:2d} {typ} " + " ".join(f"{n}={e:.3f}" for n, e in err.items()) + f"  ({time.time()-t0:.0f}s)",
              flush=True)
        W.drop()
    gf = W(None, "norm_f")
    lm = W.name(None, "lm_head")
    res = {}
    for n in names:
        tap = Taps() if n == "fp" else FQ(amax, CONFIGS[n][0])
        xf = np.stack([tap("xf", rmsnorm(H[n][t], gf, A.eps)) for t in range(T)])
        if n == "fp":
            amax["xf"] = float(np.abs(xf).max())
        best = np.full(T, -np.inf); arg = np.zeros(T, dtype=np.int64)
        for r0 in range(0, A.vocab, 16384):
            lg = xf @ rows(lm, slice(r0, r0 + 16384)).astype(np.float64).T
            m = lg.max(1); upd = m > best
            best[upd], arg[upd] = m[upd], (lg.argmax(1) + r0)[upd]
        res[n] = arg.tolist()
    out = {n: dict(top1_agree=float(np.mean(np.array(res[n]) == np.array(res["fp"]))),
                   decoded=tok.decode(res[n])) for n in names}
    print(json.dumps(out, indent=1))
    json.dump(dict(per_layer=log, final=out, tokens=ids), open(os.path.join(os.path.dirname(__file__),
              f"results_nemo_actquant_{a.suite}.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
