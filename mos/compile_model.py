"""
MoS model compiler: Hugging Face safetensors checkpoint -> mask-ROM images for the chip.

For Nemotron 3 Nano 30B-A3B (nemotron_h) this:
  1. (only with --fold) folds RMSNorm gamma into the columns of the matrices it feeds. OFF by default: on Nemotron the
     Mamba gated-norm gamma has near-zero entries on high-activation channels, and folding them turns quantization
     noise into ~40% output error even at INT8 (experiments/calibrate_nemotron.py). Gamma stays in the norm unit.
  2. quantizes every large matrix to INT4 per output row (mos/numerics.quantize_weights),
  3. packs rows into fixed ROM banks (BANK_WEIGHTS INT4 cells, whole rows only, 2 weights per byte, low nibble first),
  4. assigns layers, in pipeline order, to weight dies (die boundaries fall on layer boundaries),
  5. writes  rom/die{N}.rom      : concatenated banks (the bits that become via/metal masks)
             rom/die{N}.scales   : per-row FP32 weight scales (fold into requant M/SH once activations are calibrated)
             consts.safetensors  : small hardwired constants (Mamba A/D/dt_bias/conv1d, router fp16, e_score bias)
             manifest.json       : tensor -> die/bank/byte offset/rows/cols/scale offset/sha256 + error stats
             rom_report.md       : totals, die map, quantization error by role
Streaming: one tensor (row chunks) at a time, so RAM stays ~2-3 GB even for the 352M-weight embedding.

usage: python -m mos.compile_model CKPT_DIR OUT_DIR [--die-gbit 80] [--limit-layers N]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict

import numpy as np

from mos.numerics import W_MAX, W_MIN, dequant_grouped, quantize_weights_grouped

BANK_WEIGHTS = 131_072           # one ROM bank = 512 kbit = 131,072 INT4 cells (same macro size as perf_model SRAM)
ROW_CHUNK = 4096                 # rows processed at once (bounds RAM; grouped quant works in float64)


# --------------------------------------------------------------------------- model description
def layer_kinds(cfg: dict) -> list[str]:
    return list(cfg["hybrid_override_pattern"])           # M = Mamba-2, E = MoE, * = attention


def role_of(name: str) -> str:
    if name == "backbone.embeddings.weight":
        return "embed"
    if name == "lm_head.weight":
        return "lm_head"
    if ".experts." in name:
        return "expert_" + ("up" if "up_proj" in name else "down")
    if ".shared_experts." in name:
        return "shared_" + ("up" if "up_proj" in name else "down")
    for k in ("q_proj", "k_proj", "v_proj", "o_proj"):
        if k in name:
            return "attn_" + k[0]
    if "in_proj" in name:
        return "mamba_in"
    if "out_proj" in name:
        return "mamba_out"
    return "const"


def gamma_for(name: str, kinds: list[str]) -> str | None:
    """Which RMSNorm weight multiplies this matrix's input channels (to fold into its columns)."""
    if name == "lm_head.weight":
        return "backbone.norm_f.weight"
    m = re.match(r"backbone\.layers\.(\d+)\.mixer\.(.*)", name)
    if not m:
        return None
    i, rest = m.group(1), m.group(2)
    pre = f"backbone.layers.{i}.norm.weight"
    if rest.endswith(("q_proj.weight", "k_proj.weight", "v_proj.weight", "in_proj.weight", "up_proj.weight",
                      "gate.weight")):
        return pre
    if rest == "out_proj.weight":
        return f"backbone.layers.{i}.mixer.norm.weight"         # Mamba gated RMSNorm before out_proj
    return None                                                 # o_proj, down_proj: input not normed


def layer_index(name: str) -> int:
    """Pipeline order: embed = -1, layers 0..51, lm_head = 52."""
    if name.startswith("backbone.embeddings"):
        return -1
    m = re.match(r"backbone\.layers\.(\d+)\.", name)
    return int(m.group(1)) if m else 10_000


# --------------------------------------------------------------------------- quantization
def quant_rows(w: np.ndarray, group: int = 0):
    """INT4 + error stats. group=0: one scale per row (numerics.quantize_weights) -> (q, s, None, st).
    group=G: two-level scales (numerics.quantize_weights_grouped) -> (q, s_unit, k, st); st['se_g128'] then holds
    the per-row error, as the reference."""
    if group:
        q, k, s_unit = quantize_weights_grouped(w, group)
        err = dequant_grouped(q, k, s_unit) - w
        qr, sr, _, str_ = quant_rows(w, 0)
        st = dict(se=float((err ** 2).sum()), ss=str_["ss"], se_g128=str_["se"], maxerr=float(np.abs(err).max()))
        return q, s_unit.astype(np.float32), k, st
    amax = np.abs(w).max(axis=1)
    amax[amax == 0] = 1.0
    s = (amax / W_MAX).astype(np.float32)
    q = np.clip(np.rint(w / s[:, None]), W_MIN, W_MAX).astype(np.int8)
    err = q.astype(np.float32) * s[:, None] - w
    # reference: group-128 scales (what GPU INT4 formats use) to show what per-row costs
    g = 128 if w.shape[1] % 128 == 0 else w.shape[1]
    wg = w.reshape(w.shape[0], -1, g)
    sg = np.abs(wg).max(axis=2, keepdims=True) / W_MAX
    sg[sg == 0] = 1.0
    eg = np.clip(np.rint(wg / sg), W_MIN, W_MAX) * sg - wg
    st = dict(se=float((err.astype(np.float64) ** 2).sum()), ss=float((w.astype(np.float64) ** 2).sum()),
              se_g128=float((eg.astype(np.float64) ** 2).sum()), maxerr=float(np.abs(err).max()))
    return q, s, None, st


def pack_nibbles(q: np.ndarray) -> bytes:
    u = (q.astype(np.int16) & 0xF).astype(np.uint8).ravel()
    if u.size % 2:
        u = np.append(u, 0)
    return (u[0::2] | (u[1::2] << 4)).tobytes()


# --------------------------------------------------------------------------- compiler
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ckpt")
    ap.add_argument("out")
    ap.add_argument("--die-gbit", type=float, default=80.0,
                    help="ROM bits per weight die (800 mm2 x 100 Mb/mm2 next-gen density = 80 Gbit)")
    ap.add_argument("--group", type=int, default=64,
                    help="columns per 8-bit group multiplier (two-level scales); 0 = one scale per row")
    ap.add_argument("--fold", action="store_true", help="fold RMSNorm gamma into weights (harmful on Nemotron)")
    ap.add_argument("--limit-layers", type=int, default=None, help="only compile layers < N (smoke test)")
    a = ap.parse_args()

    import torch
    from safetensors import safe_open
    from safetensors.torch import save_file

    cfg = json.load(open(os.path.join(a.ckpt, "config.json")))
    kinds = layer_kinds(cfg)
    idx = json.load(open(os.path.join(a.ckpt, "model.safetensors.index.json")))["weight_map"]
    names = sorted(idx, key=lambda n: (layer_index(n), n))
    if a.limit_layers is not None:
        names = [n for n in names if layer_index(n) < a.limit_layers]
    os.makedirs(os.path.join(a.out, "rom"), exist_ok=True)

    handles: dict[str, object] = {}

    def get(n: str) -> torch.Tensor:
        f = idx[n]
        if f not in handles:
            handles[f] = safe_open(os.path.join(a.ckpt, f), framework="pt")
        return handles[f].get_tensor(n)

    die_bits = a.die_gbit * 1e9
    die, die_used_bits, cur_layer = 0, 0.0, None
    rom_f = open(os.path.join(a.out, "rom", f"die{die}.rom"), "wb")
    sc_f = open(os.path.join(a.out, "rom", f"die{die}.scales"), "wb")
    gs_f = open(os.path.join(a.out, "rom", f"die{die}.gscale"), "wb")
    bank_in_die = 0
    manifest = dict(model=cfg.get("_name_or_path", "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16"),
                    license="NVIDIA Open Model License", bank_weights=BANK_WEIGHTS,
                    format="INT4 two's complement, 2 per byte, low nibble = even column; rows never split across "
                           "banks; bank padded to BANK_WEIGHTS/2 bytes",
                    weight_format=(f"INT4 + UINT8 group multiplier k per {a.group} columns + per-row FP32 s_unit "
                                   "(w = q * k * s_unit); k in rom/die*.gscale, row-major [rows, cols/group]"
                                   if a.group else "INT4, one FP32 scale per row"),
                    norm_folding=("RMSNorm gamma folded into input columns before quantization" if a.fold else
                                  "none: gamma kept as per-channel constants in consts.safetensors"),
                    tensors={}, dies=[])
    consts: dict[str, torch.Tensor] = {}
    by_role = defaultdict(lambda: dict(n=0, params=0, se=0.0, ss=0.0, se_g128=0.0, maxerr=0.0, banks=0))
    t0 = time.time()
    done_params = 0
    total_params = 0

    def new_die():
        nonlocal die, rom_f, sc_f, gs_f, die_used_bits, bank_in_die
        rom_f.close(); sc_f.close(); gs_f.close()
        manifest["dies"].append(dict(die=die, banks=bank_in_die, bits=die_used_bits))
        die += 1
        die_used_bits, bank_in_die = 0.0, 0
        rom_f = open(os.path.join(a.out, "rom", f"die{die}.rom"), "wb")
        sc_f = open(os.path.join(a.out, "rom", f"die{die}.scales"), "wb")
        gs_f = open(os.path.join(a.out, "rom", f"die{die}.gscale"), "wb")

    # bits per layer, to place whole layers on a die
    def layer_bits(li: int) -> float:
        return sum(np.prod(idx_shape[n]) * (4 + (8 / a.group if a.group else 0)) for n in names if layer_index(n) == li and role_of(n) != "const")

    idx_shape = {}
    for n in names:
        f = idx[n]
        if f not in handles:
            handles[f] = safe_open(os.path.join(a.ckpt, f), framework="pt")
        idx_shape[n] = tuple(handles[f].get_slice(n).get_shape())
        total_params += int(np.prod(idx_shape[n]))

    for n in names:
        role = role_of(n)
        li = layer_index(n)
        if role == "const" or n.endswith("norm.weight") or n.endswith("norm_f.weight"):
            is_norm = bool(re.search(r"(^|\.)norm(_f)?\.weight$", n))
            if not (is_norm and a.fold):        # folded norms vanish; otherwise gamma is a hardwired constant
                t = get(n)
                consts[n] = t.to(torch.float16 if "gate.weight" in n else torch.float32).contiguous()
                if "gate.weight" in n and a.fold:   # router: fold pre-norm gamma, keep fp16 (tiny, accuracy-critical)
                    g = get(gamma_for(n, kinds)).float()
                    consts[n] = (t.float() * g[None, :]).to(torch.float16).contiguous()
            done_params += int(np.prod(idx_shape[n]))
            continue
        if li != cur_layer:                     # place whole layer: start a new die if it would not fit
            lb = layer_bits(li)
            if die_used_bits > 0 and die_used_bits + lb > die_bits:
                new_die()
            cur_layer = li
        rows, cols = idx_shape[n]
        gname = gamma_for(n, kinds) if a.fold else None
        gamma = get(gname).float().numpy() if gname else None
        rows_per_bank = max(1, BANK_WEIGHTS // cols)
        bank_bytes = BANK_WEIGHTS // 2
        assert cols <= BANK_WEIGHTS, n
        first_bank, byte_off, sc_off, gs_off = bank_in_die, rom_f.tell(), sc_f.tell(), gs_f.tell()
        h = hashlib.sha256()
        st_t = dict(se=0.0, ss=0.0, se_g128=0.0, maxerr=0.0)
        t = get(n)
        chunk = max(1, ROW_CHUNK // rows_per_bank) * rows_per_bank   # chunk = whole banks, so bank k = rows k*rpb..
        for r0 in range(0, rows, chunk):
            w = t[r0:r0 + chunk].float().numpy()
            if gamma is not None:
                w = w * gamma[None, :]
            q, s, kg, st = quant_rows(w, a.group)
            if kg is not None:
                gs_f.write(kg.tobytes())
            for k in ("se", "ss", "se_g128"):
                st_t[k] += st[k]
            st_t["maxerr"] = max(st_t["maxerr"], st["maxerr"])
            sc_f.write(s.astype("<f4").tobytes())
            for b0 in range(0, q.shape[0], rows_per_bank):
                blk = pack_nibbles(q[b0:b0 + rows_per_bank])
                blk += b"\0" * (bank_bytes - len(blk))
                rom_f.write(blk)
                h.update(blk)
                bank_in_die += 1
        del t
        nbanks = bank_in_die - first_bank
        die_used_bits += rows * cols * 4 + (rows * cols // a.group * 8 if a.group else 0)
        manifest["tensors"][n] = dict(role=role, layer=li, kind=(kinds[li] if 0 <= li < len(kinds) else role),
                                      shape=[rows, cols], die=die, first_bank=first_bank, banks=nbanks,
                                      byte_offset=byte_off, rows_per_bank=rows_per_bank, scale_offset=sc_off,
                                      gamma_folded=gname, sha256=h.hexdigest(), group=a.group,
                                      gscale_offset=gs_off if a.group else None,
                                      rel_rms_err=(st_t["se"] / st_t["ss"]) ** 0.5 if st_t["ss"] else 0.0,
                                      rel_rms_err_g128=(st_t["se_g128"] / st_t["ss"]) ** 0.5 if st_t["ss"] else 0.0)
        r = by_role[role]
        r["n"] += 1; r["params"] += rows * cols; r["banks"] += nbanks
        for k in ("se", "ss", "se_g128"):
            r[k] += st_t[k]
        r["maxerr"] = max(r["maxerr"], st_t["maxerr"])
        done_params += rows * cols
        if r["n"] % 256 == 1 or role not in ("expert_up", "expert_down"):
            el = time.time() - t0
            print(f"[{done_params / total_params * 100:5.1f}%  {el / 60:5.1f} min] die{die} L{li:>2} {role:<11} "
                  f"{rows}x{cols}  err {manifest['tensors'][n]['rel_rms_err'] * 100:.1f}%", flush=True)

    rom_f.close(); sc_f.close(); gs_f.close()
    manifest["dies"].append(dict(die=die, banks=bank_in_die, bits=die_used_bits))
    save_file(consts, os.path.join(a.out, "consts.safetensors"))
    manifest["roles"] = {k: dict(n=v["n"], params=v["params"], banks=v["banks"],
                                 rel_rms_err=(v["se"] / v["ss"]) ** 0.5 if v["ss"] else 0.0,
                                 rel_rms_err_g128=(v["se_g128"] / v["ss"]) ** 0.5 if v["ss"] else 0.0,
                                 max_abs_err=v["maxerr"]) for k, v in by_role.items()}
    manifest["totals"] = dict(params_checkpoint=total_params,
                              params_rom=sum(v["params"] for v in by_role.values()),
                              params_consts=sum(int(t.numel()) for t in consts.values()),
                              banks=sum(d["banks"] for d in manifest["dies"]), dies=len(manifest["dies"]),
                              rom_bytes=sum(d["banks"] for d in manifest["dies"]) * BANK_WEIGHTS // 2,
                              die_gbit=a.die_gbit, minutes=(time.time() - t0) / 60)
    json.dump(manifest, open(os.path.join(a.out, "manifest.json"), "w"), indent=1)
    write_report(manifest, os.path.join(a.out, "rom_report.md"))
    print(open(os.path.join(a.out, "rom_report.md")).read())


def write_report(m: dict, path: str) -> None:
    t = m["totals"]
    L = [f"# ROM compile report: {m['model']}", "",
         f"- checkpoint params: {t['params_checkpoint']:,}",
         f"- in mask ROM: {t['params_rom']:,} weights; format: {m.get('weight_format', 'INT4 per row')}",
         f"- hardwired constants (not ROM): {t['params_consts']:,} values (Mamba A/D/dt/conv, router fp16)",
         f"- ROM banks: {t['banks']:,} x {m['bank_weights']:,} cells; image {t['rom_bytes'] / 1e9:.2f} GB",
         f"- weight dies @ {t['die_gbit']:.0f} Gbit/die: {t['dies']}",
         f"- compile time: {t['minutes']:.1f} min", "",
         "| die | banks | Gbit used |", "|---:|---:|---:|"]
    L += [f"| {d['die']} | {d['banks']:,} | {d['bits'] / 1e9:.1f} |" for d in m["dies"]]
    L += ["", "| role | tensors | weights | banks | rel RMS err (this format) | ref: per-row INT4 (or g128 if per-row) |",
          "|---|---:|---:|---:|---:|---:|"]
    for k, v in sorted(m["roles"].items(), key=lambda kv: -kv[1]["params"]):
        L.append(f"| {k} | {v['n']:,} | {v['params']:,} | {v['banks']:,} | {v['rel_rms_err'] * 100:.1f}% | "
                 f"{v['rel_rms_err_g128'] * 100:.1f}% |")
    open(path, "w").write("\n".join(L) + "\n")


if __name__ == "__main__":
    sys.exit(main())
