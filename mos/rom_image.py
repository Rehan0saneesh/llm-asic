"""
Read tensors back out of a compiled MoS ROM image (see mos/compile_model.py), and verify the image.

  python -m mos.rom_image verify OUT_DIR [CKPT_DIR] [--sample N]
    - re-hashes every tensor's banks against manifest sha256 (catches SD-card corruption)
    - if CKPT_DIR given: for N sampled tensors, re-quantizes from the checkpoint and checks the decoded
      ROM contents are identical, bit for bit
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random

import numpy as np


def load_manifest(out: str) -> dict:
    return json.load(open(os.path.join(out, "manifest.json")))


def read_tensor(out: str, name: str, man: dict | None = None, rows: slice | None = None
                ) -> tuple[np.ndarray, np.ndarray]:
    """-> (int4 values as int8 [rows, cols], per-row fp32 scales)."""
    man = man or load_manifest(out)
    t = man["tensors"][name]
    R, C = t["shape"]
    rpb, bank_bytes = t["rows_per_bank"], man["bank_weights"] // 2
    r0, r1 = (0, R) if rows is None else (rows.start or 0, min(rows.stop, R))
    b0, b1 = r0 // rpb, (r1 - 1) // rpb + 1
    with open(os.path.join(out, "rom", f"die{t['die']}.rom"), "rb") as f:
        f.seek(t["byte_offset"] + b0 * bank_bytes)
        raw = np.frombuffer(f.read((b1 - b0) * bank_bytes), dtype=np.uint8).reshape(b1 - b0, bank_bytes)
    used = (rpb * C + 1) // 2
    out_rows = []
    for k in range(b1 - b0):
        u = raw[k, :used]
        nib = np.empty(u.size * 2, dtype=np.uint8)
        nib[0::2], nib[1::2] = u & 0xF, u >> 4
        q = ((nib.astype(np.int16) ^ 8) - 8).astype(np.int8)[: rpb * C].reshape(rpb, C)
        out_rows.append(q)
    q = np.concatenate(out_rows)[: (b1 - b0) * rpb]
    first = b0 * rpb
    q = q[r0 - first: r1 - first]
    with open(os.path.join(out, "rom", f"die{t['die']}.scales"), "rb") as f:
        f.seek(t["scale_offset"] + 4 * r0)
        s = np.frombuffer(f.read(4 * (r1 - r0)), dtype="<f4").copy()
    return q, s


def read_gscale(out: str, name: str, man: dict | None = None, rows: slice | None = None) -> np.ndarray | None:
    """UINT8 group multipliers k [rows, cols/group] for a grouped image, else None."""
    man = man or load_manifest(out)
    t = man["tensors"][name]
    if not t.get("group"):
        return None
    R, C = t["shape"]
    ng = C // t["group"]
    r0, r1 = (0, R) if rows is None else (rows.start or 0, min(rows.stop, R))
    with open(os.path.join(out, "rom", f"die{t['die']}.gscale"), "rb") as f:
        f.seek(t["gscale_offset"] + r0 * ng)
        return np.frombuffer(f.read((r1 - r0) * ng), dtype=np.uint8).reshape(r1 - r0, ng).copy()


def read_requant(out: str, name: str, man: dict | None = None, rows: slice | None = None):
    """Hardwired (M, SH) per row from rom/die*.requant (mos/requant_from_calib.py), or None if not calibrated."""
    man = man or load_manifest(out)
    t = man["tensors"][name]
    if t.get("requant_offset") is None:
        return None
    R = t["shape"][0]
    r0, r1 = (0, R) if rows is None else (rows.start or 0, min(rows.stop, R))
    dt = np.dtype([("m", "<u2"), ("sh", "u1")])
    with open(os.path.join(out, "rom", f"die{t['die']}.requant"), "rb") as f:
        f.seek(t["requant_offset"] + r0 * dt.itemsize)
        rec = np.frombuffer(f.read((r1 - r0) * dt.itemsize), dtype=dt)
    return rec["m"].astype(np.int64), rec["sh"].astype(np.int64)


def verify(out: str, ckpt: str | None, sample: int) -> bool:
    man = load_manifest(out)
    bank_bytes = man["bank_weights"] // 2
    ok = True
    files = {}
    for n, t in man["tensors"].items():
        f = files.setdefault(t["die"], open(os.path.join(out, "rom", f"die{t['die']}.rom"), "rb"))
        f.seek(t["byte_offset"])
        h = hashlib.sha256()
        for _ in range(t["banks"]):
            h.update(f.read(bank_bytes))
        if h.hexdigest() != t["sha256"]:
            print("HASH MISMATCH", n); ok = False
    print(f"hash check: {len(man['tensors'])} tensors, {'OK' if ok else 'FAILED'}")
    if ckpt:
        import torch  # noqa: F401
        from safetensors import safe_open
        from mos.compile_model import quant_rows
        idx = json.load(open(os.path.join(ckpt, "model.safetensors.index.json")))["weight_map"]
        rng = random.Random(0)
        names = list(man["tensors"])
        pick = sorted(set(rng.sample(names, min(sample, len(names)))) |
                      {n for n in names if man["tensors"][n]["role"] in ("attn_q", "mamba_in", "lm_head")})
        for n in pick:
            t = man["tensors"][n]
            with safe_open(os.path.join(ckpt, idx[n]), framework="pt") as sf:
                rows = min(t["shape"][0], 512)
                w = sf.get_slice(n)[:rows].float().numpy()
                if t["gamma_folded"]:
                    with safe_open(os.path.join(ckpt, idx[t["gamma_folded"]]), framework="pt") as sg:
                        w = w * sg.get_tensor(t["gamma_folded"]).float().numpy()[None, :]
            q_ref, s_ref, k_ref, _ = quant_rows(w, t.get("group") or 0)
            q, s = read_tensor(out, n, man, slice(0, rows))
            k = read_gscale(out, n, man, slice(0, rows))
            same = np.array_equal(q, q_ref) and np.array_equal(s, s_ref) and (
                (k is None and k_ref is None) or np.array_equal(k, k_ref))
            ok &= same
            print(f"  {'OK ' if same else 'BAD'} {n} rows 0..{rows}")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["verify"])
    ap.add_argument("out")
    ap.add_argument("ckpt", nargs="?")
    ap.add_argument("--sample", type=int, default=20)
    a = ap.parse_args()
    raise SystemExit(0 if verify(a.out, a.ckpt, a.sample) else 1)


if __name__ == "__main__":
    main()
