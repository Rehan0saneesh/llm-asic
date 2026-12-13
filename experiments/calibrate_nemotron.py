#!/usr/bin/env python3
"""
Layer-streaming CPU pass over Nemotron 3 Nano 30B-A3B (7.6 GB RAM is enough: one block resident at a time).

For each block, in pipeline order, the same calibration tokens are pushed through TWICE:
  fp   : original BF16 checkpoint weights                     -> records activation absmax at every matmul
                                                                  (input -> static INT8 scale s_x, output -> s_y)
  chip : weights DECODED FROM THE COMPILED MASK-ROM IMAGE       -> INT4 per-row, RMSNorm gamma already folded in
         (norm weights set to 1, router from consts.safetensors)    (so this checks the actual artifact, end to end)
At the end both logit sets are compared: top-1 agreement, KL(fp || chip), perplexity of each.
This is WEIGHT-ONLY INT4 (activations stay bf16): the effect of the INT8 static activation format is not included.

Outputs: OUT/calib.json (per-tensor s_x, s_y; per-expert for routed experts) and experiments/results_nemotron_w4.json

usage: .venv/bin/python experiments/calibrate_nemotron.py CKPT_DIR ROM_DIR [--tokens 256]
"""
from __future__ import annotations

import argparse
import ctypes
import gc
import json
import math
import os
import sys
import time
import types
from collections import defaultdict
from pathlib import Path

import torch
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mos.rom_image import load_manifest, read_gscale, read_tensor  # noqa: E402

TEXT = """The history of computing is a story of making machines do more work with less energy. Early electronic
computers filled entire rooms and used thousands of vacuum tubes, each one a small heater that could fail at any
moment. The transistor changed everything: it was smaller, cooler and far more reliable. Engineers soon learned to
put many transistors on a single piece of silicon, and the integrated circuit was born. Since then the number of
transistors on a chip has doubled roughly every two years.

Q: A train leaves the station at 9:00 and travels at 80 kilometres per hour. How far has it gone by 11:30?
A: Between 9:00 and 11:30 is 2.5 hours, so the train travels 80 * 2.5 = 200 kilometres.

def fibonacci(n):
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return a

In biology, the cell is the basic unit of life. Every cell is surrounded by a membrane that controls what enters
and leaves. Inside, the nucleus stores genetic information as DNA, while the mitochondria convert nutrients into
energy the cell can use. Plants also contain chloroplasts, which capture sunlight and turn it into sugar through
photosynthesis. The capital of France is Paris, the capital of Japan is Tokyo, and the capital of Canada is Ottawa."""


_libc = ctypes.CDLL("libc.so.6")
NOFOLD = bool(os.environ.get("MOS_NOFOLD"))   # keep RMSNorm gamma in the norm unit instead of folding it


def fake_quant(w: torch.Tensor, mode: str) -> torch.Tensor:
    """Candidate hardwired formats. row: INT4 per row (current). rowclip: INT4 per row, MSE-optimal clip.
    gNN: INT4 with one scale per NN input columns. int8: INT8 per row. int6: INT6 per row."""
    bits = {"int8": 8, "int6": 6, "int5": 5}.get(mode, 4)
    qmax = 2 ** (bits - 1) - 1
    if mode.startswith("g") and mode.endswith("k8"):     # exact hardware format = numerics.quantize_weights_grouped
        g = int(mode[1:-2])
        wg = w.view(w.shape[0], -1, g)
        gmax = wg.abs().amax(-1)
        rmax = gmax.amax(1, keepdim=True).clamp_min(1e-30)
        k = (gmax / rmax * 255).ceil().clamp(1, 255)
        s = (k * rmax / 7 / 255)[:, :, None]
        return ((wg / s).round().clamp(-8, 7) * s).view_as(w)
    if mode.startswith("g"):
        g = int(mode[1:])
        wg = w.view(w.shape[0], -1, g)
        s = (wg.abs().amax(-1, keepdim=True) / qmax).clamp_min(1e-30)
        return ((wg / s).round().clamp(-qmax - 1, qmax) * s).view_as(w)
    amax = w.abs().amax(1, keepdim=True).clamp_min(1e-30)
    if mode != "rowclip":
        s = amax / qmax
        return (w / s).round().clamp(-qmax - 1, qmax) * s
    best, best_err = None, None
    for c in torch.linspace(0.3, 1.0, 15):
        s = amax * c / qmax
        wq = (w / s).round().clamp(-qmax - 1, qmax) * s
        e = (wq - w).pow(2).sum(1, keepdim=True)
        if best is None:
            best, best_err = wq, e
        else:
            m = e < best_err
            best = torch.where(m, wq, best)
            best_err = torch.minimum(e, best_err)
    return best


def stat_update(d: dict, key: str, t: torch.Tensor) -> None:
    v = float(t.detach().abs().max()) if t.numel() else 0.0
    d[key] = max(d.get(key, 0.0), v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ckpt")
    ap.add_argument("rom")
    ap.add_argument("--tokens", type=int, default=256)
    ap.add_argument("--layers", type=int, default=None, help="smoke test: stop after N blocks (no metrics)")
    a = ap.parse_args()
    torch.set_grad_enabled(False)
    torch.set_num_threads(os.cpu_count() or 4)

    from safetensors import safe_open
    from transformers import AutoConfig, AutoTokenizer
    from transformers.models.nemotron_h import modeling_nemotron_h as nh

    cfg = AutoConfig.from_pretrained(a.ckpt)
    cfg._attn_implementation = "sdpa"
    tok = AutoTokenizer.from_pretrained(a.ckpt)
    ids = tok(TEXT, return_tensors="pt").input_ids[:, : a.tokens]
    T = ids.shape[1]
    print(f"{T} calibration tokens, {cfg.num_hidden_layers} blocks: {''.join(cfg.hybrid_override_pattern)}", flush=True)

    idx = json.load(open(os.path.join(a.ckpt, "model.safetensors.index.json")))["weight_map"]
    handles: dict[str, object] = {}

    def W(n: str) -> torch.Tensor:
        f = idx[n]
        if f not in handles:
            handles[f] = safe_open(os.path.join(a.ckpt, f), framework="pt")
        return handles[f].get_tensor(n)

    man = load_manifest(a.rom)
    global NOFOLD
    NOFOLD = NOFOLD or man.get("norm_folding", "").startswith("none")   # image built without folding
    consts = {}
    with safe_open(os.path.join(a.rom, "consts.safetensors"), framework="pt") as cf:
        for k in cf.keys():
            consts[k] = cf.get_tensor(k)

    def R(n: str) -> torch.Tensor:                      # dequantized ROM contents (INT4 * per-row scale)
        mode = os.environ.get("MOS_QMODE")              # experiment: fake-quantize folded fp weights instead
        if os.environ.get("MOS_NOQUANT") or mode:        # NOQUANT: folded but unquantized -> must match fp
            w = W(n).float()
            g = None if NOFOLD else man["tensors"][n]["gamma_folded"]
            w = w * W(g).float()[None, :] if g else w
            if mode:
                w = fake_quant(w, mode)
            return w.to(torch.bfloat16)
        q, s = read_tensor(a.rom, n, man)
        k = read_gscale(a.rom, n, man)
        qt, st = torch.from_numpy(q), torch.from_numpy(s)
        if k is None:
            return (qt.float() * st[:, None]).to(torch.bfloat16)
        ng = k.shape[1]                                  # grouped image: w = q * k * s_unit
        w = qt.view(q.shape[0], ng, -1).float() * (torch.from_numpy(k).float() * st[:, None])[:, :, None]
        return w.view(q.shape).to(torch.bfloat16)

    stats: dict[str, float] = {}
    t0 = time.time()

    # ---- embedding
    emb_fp = W("backbone.embeddings.weight")
    h_fp = F.embedding(ids, emb_fp)
    del emb_fp
    h_q = F.embedding(ids, R("backbone.embeddings.weight"))
    stat_update(stats, "backbone.embeddings.weight:out", h_fp)

    for li in range(a.layers or cfg.num_hidden_layers):
        torch.set_default_dtype(torch.bfloat16)          # build in bf16: fp32 init of 128 experts = 5.1 GB peak
        blk = nh.NemotronHBlock(cfg, li).to(torch.bfloat16).eval()
        torch.set_default_dtype(torch.float32)
        pre = f"backbone.layers.{li}."
        kind = blk.block_type

        def load(chip: bool) -> None:
            sd = blk.state_dict()
            for k in sd:
                full = pre + k
                if k.startswith("mixer.experts.") and k.split(".")[-1] in ("up_proj", "down_proj"):
                    p = k.split(".")[-1]
                    for e in range(cfg.n_routed_experts):
                        n = f"{pre}mixer.experts.{e}.{p}.weight"
                        sd[k][e].copy_(R(n) if chip else W(n))
                    continue
                if full not in idx:
                    continue                                    # buffers not in checkpoint
                if chip and full in man["tensors"]:
                    sd[k].copy_(R(full))
                elif chip and not NOFOLD and (k == "norm.weight" or k == "mixer.norm.weight"):
                    sd[k].fill_(1.0)                            # gamma folded into the next matrix
                elif chip and full in consts and not (NOFOLD and k == "mixer.gate.weight"):
                    sd[k].copy_(consts[full].to(sd[k].dtype))
                else:
                    sd[k].copy_(W(full).to(sd[k].dtype))

        # ---- hooks: every nn.Linear input/output absmax (fp pass only)
        recording = {"on": False}
        hooks = []
        for mn, mod in blk.named_modules():
            if isinstance(mod, torch.nn.Linear):
                key = pre + mn + ".weight"

                def hk(_m, inp, out, key=key):
                    if recording["on"]:
                        stat_update(stats, key + ":in", inp[0])
                        stat_update(stats, key + ":out", out)
                hooks.append(mod.register_forward_hook(hk))
        if kind == "moe":
            ex = blk.mixer.experts

            def ex_fwd(self, hs, top_k_index, top_k_weights):
                out = torch.zeros_like(hs)
                for e in range(self.num_experts):
                    pos, slot = torch.where(top_k_index == e)          # token rows, top-k slot
                    if pos.numel() == 0:
                        continue
                    x = hs[pos]
                    u = F.linear(x, self.up_proj[e])
                    hdn = self.act_fn(u)
                    d = F.linear(hdn, self.down_proj[e])
                    if recording["on"]:
                        stat_update(stats, f"{pre}mixer.experts.{e}.up_proj.weight:in", x)
                        stat_update(stats, f"{pre}mixer.experts.{e}.up_proj.weight:out", u)
                        stat_update(stats, f"{pre}mixer.experts.{e}.down_proj.weight:in", hdn)
                        stat_update(stats, f"{pre}mixer.experts.{e}.down_proj.weight:out", d)
                    out.index_add_(0, pos, (d * top_k_weights[pos, slot, None]).to(out.dtype))
                return out
            ex.forward = types.MethodType(ex_fwd, ex)

        load(chip=False)
        recording["on"] = True
        h_fp = blk(h_fp)
        recording["on"] = False
        load(chip=True)
        h_q = blk(h_q)
        for hk_ in hooks:
            hk_.remove()
        if kind == "moe":
            del blk.mixer.experts.forward              # break the method <-> module reference cycle
        del blk, hooks
        gc.collect()                                   # MoE block = 2.5 GB: must be gone before the next one
        _libc.malloc_trim(0)
        rel = float((h_q.float() - h_fp.float()).norm() / h_fp.float().norm())
        print(f"[{(time.time() - t0) / 60:5.1f} min] L{li:>2} {kind:<16} residual rel. diff chip vs fp: "
              f"{rel * 100:6.2f}%", flush=True)

    if a.layers:
        return
    # ---- final norm + lm head
    def head(h: torch.Tensor, chip: bool) -> torch.Tensor:
        x = h.float()
        x = x * torch.rsqrt(x.pow(2).mean(-1, keepdim=True) + cfg.norm_eps)
        if not chip or NOFOLD:
            x = x * W("backbone.norm_f.weight").float()
        if not chip:
            stat_update(stats, "lm_head.weight:in", x)
        w = (R("lm_head.weight") if chip else W("lm_head.weight")).float()
        return x @ w.T

    lg_fp = head(h_fp, False)[0]
    stat_update(stats, "lm_head.weight:out", lg_fp)
    lg_q = head(h_q, True)[0]
    tgt = ids[0, 1:]
    lp_fp, lp_q = F.log_softmax(lg_fp[:-1], -1), F.log_softmax(lg_q[:-1], -1)
    nll_fp = float(-lp_fp.gather(1, tgt[:, None]).mean())
    nll_q = float(-lp_q.gather(1, tgt[:, None]).mean())
    kl = float((lp_fp.exp() * (lp_fp - lp_q)).sum(-1).mean())
    agree = float((lg_fp.argmax(-1) == lg_q.argmax(-1)).float().mean())
    acc_fp = float((lg_fp[:-1].argmax(-1) == tgt).float().mean())
    acc_q = float((lg_q[:-1].argmax(-1) == tgt).float().mean())
    res = dict(tokens=T, weight_format="INT4 per-row (compiled ROM image), activations bf16",
               ppl_fp=math.exp(nll_fp), ppl_chip=math.exp(nll_q), kl_fp_chip=kl, top1_agreement=agree,
               next_token_acc_fp=acc_fp, next_token_acc_chip=acc_q, minutes=(time.time() - t0) / 60)
    print(json.dumps(res, indent=1))
    tag = (os.environ.get("MOS_QMODE") or "rom") + ("_nofold" if NOFOLD else "")
    res["mode"] = tag
    json.dump(res, open(ROOT / "experiments" / f"results_nemotron_{tag}.json", "w"), indent=1)

    # ---- calibration file: static INT8 scales per tensor (absmax / 127)
    cal = defaultdict(dict)
    for k, v in stats.items():
        n, io = k.rsplit(":", 1)
        cal[n]["s_x" if io == "in" else "s_y"] = v / 127
    json.dump(dict(method=f"absmax over {T} tokens / 127", tensors=cal), open(os.path.join(a.rom, "calib.json"), "w"),
              indent=0)
    print(f"calib.json: {len(cal)} tensors")


if __name__ == "__main__":
    main()
