#!/usr/bin/env python3
"""
Real Nemotron 3 Nano weights -> hardwired RTL tiles, decoded straight out of the compiled mask-ROM image.

  .venv/bin/python rtl/nemotron_tiles/build_tiles.py OUT_DIR      (OUT_DIR = mos/compile_model.py output)

1. For one tensor of each kind (attention q_proj, Mamba-2 in_proj, routed expert up/down, shared expert, LM head)
   take a 64x64 block (first 64 rows / first 64 input columns) of the INT4 ROM contents + the real per-row scales,
   generate a rom-style unit (weights2rtl, 8 lanes), and check it bit-exact in Verilator (rtl/test_matvec.run).
2. Put a 16x16 real-weight block (attention q_proj) into the Tiny-Tapeout-format core + wrapper, run the pin-level
   sim, and write asap7/src/ for the ORFS ASAP7 flow (asap7/config.mk) -> GDS.
Activation scales are NOT calibrated yet (needs a forward pass); s_x = 1/32 and s_y from random INT8 inputs, the
same as the synthetic tests. The weights and weight scales are the real ones.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "rtl"))
sys.path.insert(0, str(ROOT / "rtl" / "tt"))
from mos.rom_image import load_manifest, read_gscale, read_requant, read_tensor  # noqa: E402
from test_matvec import layer_from_q, layer_from_qk, run  # noqa: E402
from build_tt import build as build_tt  # noqa: E402


def pick(man: dict) -> dict[str, str]:
    """First tensor of each role, in pipeline order."""
    want = ["attn_q", "mamba_in", "expert_up", "expert_down", "shared_up", "lm_head"]
    out = {}
    for n, t in sorted(man["tensors"].items(), key=lambda kv: (kv[1]["layer"], kv[0])):
        if t["role"] in want and t["role"] not in out:
            out[t["role"]] = n
    return out


def block(out_dir: str, man: dict, name: str, rows: int, cols: int):
    """Top-left rows x cols of the ROM contents -> (layer tuple builder args). Grouped images also return k."""
    q, s = read_tensor(out_dir, name, man, slice(0, rows))
    k = read_gscale(out_dir, name, man, slice(0, rows))
    rq = read_requant(out_dir, name, man, slice(0, rows))
    if rq is not None:
        REAL_RQ[name] = rq
    cols = min(cols, q.shape[1])
    q = q[:, :cols].copy()
    if k is None:
        return q, s, None
    G = man["tensors"][name]["group"]
    if cols < G:                                   # slice inside one group: that group's k applies to all columns
        return q, s, k[:, :1].copy()
    return q, s, k[:, : cols // G].copy()


REAL_RQ: dict = {}


def layer_of(q, s, k, rng, name=None):
    """Layer tuple for the RTL generator. Uses the calibrated, hardwired (M, SH) from the ROM image when present."""
    lay = layer_from_q(q, s, rng) if k is None else layer_from_qk(q, k, s, rng)
    if name in REAL_RQ:
        m, sh = REAL_RQ[name]
        lay = (lay[0], m, sh, rng) if k is None else (lay[0], lay[1], m, sh, rng)
    return lay


def main() -> None:
    out_dir = sys.argv[1]
    man = load_manifest(out_dir)
    results = []
    print(f"{'tile':<34}{'tensor':<54}{'cycles':>7}{'vec':>5}{'mism':>6}{'nz w':>6}  requant")
    for role, name in pick(man).items():
        grouped = bool(man["tensors"][name].get("group"))
        cols = 128 if grouped else 64                  # grouped: 2 whole groups of 64
        q, s_w, k = block(out_dir, man, name, 64, cols)
        cols = q.shape[1]
        rng = np.random.default_rng(0)
        tag = f"nemo_{role}_L{man['tensors'][name]['layer']}"
        r = run(64, cols, "rom", 8, 200, synth=False, layer=layer_of(q, s_w, k, rng, name), name=tag,
                build=HERE / "build")
        r.update(tensor=name, role=role, requant="calibrated (ROM image)" if name in REAL_RQ else "synthetic")
        results.append(r)
        print(f"{tag:<34}{name:<54}{r['sim_cycles']:>7}{r['vectors']:>5}{r['mismatches']:>6}{r['nonzero_w']:>6}  {r['requant']}")

    # 16x16 real block -> TT-format core -> ASAP7 flow
    p = pick(man)
    qname = p.get("attn_q") or next(iter(p.values()))
    q, s_w, k = block(out_dir, man, qname, 16, 16)
    ok_tt = build_tt(HERE / "asap7" / "src", HERE / "asap7" / "sim", layer_of(q, s_w, k, np.random.default_rng(0), qname))
    np.savez(HERE / "asap7" / "src" / "weights.npz", wq=q, s_w=s_w, k=k if k is not None else np.zeros(0),
             tensor=qname)
    all_ok = ok_tt and all(r["mismatches"] == 0 for r in results)
    json.dump(dict(tiles=results, asap7_core=dict(tensor=qname, rows="0:16", cols="0:16", pin_sim_ok=ok_tt)),
              open(HERE / "results.json", "w"), indent=1, default=str)
    print(f"\nTT-format 16x16 core from {qname}: pin-level sim {'bit-exact' if ok_tt else 'FAILED'}")
    print("ALL BIT-EXACT" if all_ok else "MISMATCHES FOUND")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
