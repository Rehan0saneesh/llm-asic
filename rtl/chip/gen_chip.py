#!/usr/bin/env python3
"""
Generate the model-specific half of the MoS chip RTL from a compiled image (mos/chip/build_nano.py -> image.pkl):
  gen/mos_chip_cfg.svh   widths and sizes (included by mos_chip.sv)
  gen/mos_chip_rom.sv    the hardwired ROMs: weights (mos_wrom), group multipliers (mos_krom), requant (mos_rqrom),
                         tensor descriptors (mos_tdesc), LUTs (mos_lrom), constants (mos_crom), microcode (mos_prog)
ROM style "case": synthesizable constant logic (what a standard-cell flow such as SKY130 turns into gates).
"""
from __future__ import annotations

import argparse
import math
import os
import pickle
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from mos.chip import isa  # noqa: E402


def clog2(n: int) -> int:
    return max(1, math.ceil(math.log2(max(n, 2))))


def layout(img: isa.Image):
    """ROM word streams + per-tensor descriptors in the hardware layout."""
    L, gs = img.lanes, img.gs
    W, K, RQ, desc = [], [], [], []
    for t in img.tensors:
        R, C = t.q.shape
        Rp = -(-R // L) * L
        q = np.zeros((Rp, C), dtype=np.int64); q[:R] = t.q
        k = np.zeros((Rp, C // gs), dtype=np.int64); k[:R] = t.k
        desc.append((len(W), len(K), len(RQ), R, C))
        nib = (q & 0xF).reshape(Rp // L, L, C)                       # [rb, lane, col]
        sh = (np.arange(L) * 4)[None, :, None]
        W += list((nib << sh).sum(axis=1).reshape(-1))                # word (rb, j)
        kb = k.reshape(Rp // L, L, C // gs)
        K += list((kb << (np.arange(L) * 8)[None, :, None]).sum(axis=1).reshape(-1))
        assert (t.m < 65536).all() and (t.sh < 64).all()
        RQ += list((t.sh << 16) | t.m)
    return W, K, RQ, desc


def case_rom(name, aw, dw, words, signed_note=""):
    lines = [f"module {name} (input logic [{aw-1}:0] a, output logic [{dw-1}:0] d);{signed_note}",
             "    always_comb begin", "        case (a)"]
    hexw = -(-dw // 4)
    for i, v in enumerate(words):
        v = int(v) & ((1 << dw) - 1)
        if v:
            lines.append(f"            {aw}'d{i}: d = {dw}'h{v:0{hexw}x};")
    lines += [f"            default: d = '0;", "        endcase", "    end", "endmodule", ""]
    return "\n".join(lines)


def banked_rom(name, aw, dw, words, bank_aw):
    """case_rom split into 2**bank_aw-word banks (separate modules, so Yosys/ABC optimizes each bank on its own and
    the placer can spread them) plus an output mux on the high address bits. Same function as case_rom(name, ...).
    Why: one monolithic weight ROM synthesizes to a tightly shared random-logic cluster that SKY130 cannot route."""
    nb = -(-len(words) // (1 << bank_aw))
    if bank_aw <= 0 or bank_aw >= aw or nb <= 1:
        return case_rom(name, aw, dw, words)
    parts = [case_rom(f"{name}_b{b}", bank_aw, dw, words[b << bank_aw:(b + 1) << bank_aw]) for b in range(nb)]
    hw = aw - bank_aw
    top = [f"module {name} (input logic [{aw-1}:0] a, output logic [{dw-1}:0] d);  // {nb} banks x {1 << bank_aw}",
           f"    logic [{dw-1}:0] bd [{nb}];"]
    top += [f"    {name}_b{b} u_b{b} (.a(a[{bank_aw-1}:0]), .d(bd[{b}]));" for b in range(nb)]
    top += ["    always_comb begin", "        case (a[%d:%d])" % (aw - 1, bank_aw)]
    top += [f"            {hw}'d{b}: d = bd[{b}];" for b in range(nb)]
    top += ["            default: d = '0;", "        endcase", "    end", "endmodule", ""]
    return "\n".join(parts + top)


def chip_params(img: isa.Image, desc, n_w: int, n_k: int, n_rq: int) -> dict:
    L, gs = img.lanes, img.gs
    max_rows = max(d[3] for d in desc)
    max_cols = max(d[4] for d in desc)
    xw = getattr(img, "xw", 8)
    acc_bound = max(d[4] for d in desc) * 8 * (1 << (xw - 1)) * 255
    ops = {p[0] for p in img.prog}
    attn = [p for p in img.prog if p[0] == isa.ATTN]
    rt = [p for p in img.prog if p[0] == isa.ROUTER]
    hd = max([p[1 + 8] for p in attn], default=1)
    T = max([p[1 + 9] for p in attn], default=2)
    ne = max([p[1 + 3] for p in rt], default=2)
    tk = max([p[1 + 4] for p in rt], default=1)
    P = dict(
        NF=isa.NF, VM_WORDS=img.vmem_words, R8=img.r8, VA=clog2(img.vmem_words), PCW=clog2(len(img.prog)),
        LANES=L, LANESL=clog2(L) if L > 1 else 1, GS=gs, GSL=int(math.log2(gs)),
        WAW=clog2(n_w), KAW=clog2(n_k), RQAW=clog2(n_rq), TIDW=clog2(len(desc)),
        RWW=clog2(max_rows + L) + 1, CWW=clog2(max_cols) + 1, ACCW=int(math.ceil(math.log2(acc_bound))) + 2,
        LIDW=clog2(len(img.luts)), CAW=clog2(len(img.crom)),
        HDMAX=1 << clog2(hd), HDL=clog2(hd), TWL=clog2(T), NEMAX=1 << clog2(ne), NEL=clog2(ne),
        TOPK=tk, TKL=clog2(tk), XW=xw, SAMPLE=int("sampler" in img.meta))
    assert gs == 1 << P["GSL"] and L == 1 << P["LANESL"]
    return P


def generate(img: isa.Image, out: str, wrom_bank_aw: int | None = None) -> dict:
    """wrom_bank_aw: weight-ROM bank size (address bits; 0 = monolithic). Default: $MOS_WROM_BANK_AW or 8 (256-word banks: SKY130 global route closes; 1024-word banks and a monolithic ROM left 16k-50k overflowing gcells)."""
    if wrom_bank_aw is None:
        wrom_bank_aw = int(os.environ.get("MOS_WROM_BANK_AW", "8"))
    os.makedirs(out, exist_ok=True)
    assert not img.meta.get("kv_sinks"), "kv_sinks (pinned KV slots) is a golden-model experiment; the RTL has none"
    W, K, RQ, desc = layout(img)
    L = img.lanes
    P = chip_params(img, desc, len(W), len(K), len(RQ))
    with open(os.path.join(out, "mos_chip_cfg.svh"), "w") as f:
        f.write("// generated by rtl/chip/gen_chip.py -- model-specific sizes\n")
        for k_, v in P.items():
            f.write(f"localparam int {k_} = {v};\n")

    parts = ["// generated by rtl/chip/gen_chip.py: hardwired ROM contents of the compiled model", ""]
    parts.append(banked_rom("mos_wrom", P["WAW"], 4 * L, W, wrom_bank_aw))
    parts.append(case_rom("mos_krom", P["KAW"], 8 * L, K))
    parts.append(case_rom("mos_rqrom", P["RQAW"], 22, RQ))
    lw = []
    for t in img.luts:
        lw += list(np.asarray(t, dtype=np.int64) & 0xFFFF)
    parts.append(case_rom("mos_lrom", P["LIDW"] + 8, 16, lw))
    parts.append(case_rom("mos_crom", P["CAW"], 32, [c & 0xFFFFFFFF for c in img.crom]))
    # tensor descriptors
    td = [f"module mos_tdesc (input logic [{P['TIDW']-1}:0] tid, output logic [{P['WAW']-1}:0] wbase,",
          f"    output logic [{P['KAW']-1}:0] kbase, output logic [{P['RQAW']-1}:0] rqbase,",
          f"    output logic [{P['RWW']-1}:0] rows, output logic [{P['CWW']-1}:0] cols);",
          "    always_comb begin", "        wbase = '0; kbase = '0; rqbase = '0; rows = '0; cols = '0;",
          "        case (tid)"]
    for i, (wb, kb, rb, r, c) in enumerate(desc):
        td.append(f"            {P['TIDW']}'d{i}: begin wbase = {wb}; kbase = {kb}; rqbase = {rb}; rows = {r}; "
                  f"cols = {c}; end  // {img.tensors[i].name}")
    td += ["            default: ;", "        endcase", "    end", "endmodule", ""]
    parts.append("\n".join(td))
    # microcode
    pg = [f"module mos_prog (input logic [{P['PCW']-1}:0] pc, output logic [3:0] op, "
          f"output logic [{isa.NF*32-1}:0] f);", "    always_comb begin", "        op = '0; f = '0;",
          "        case (pc)"]
    for i, row in enumerate(img.prog):
        flat = 0
        for k_, v in enumerate(row[1:]):
            flat |= (int(v) & 0xFFFFFFFF) << (32 * k_)
        pg.append(f"            {P['PCW']}'d{i}: begin op = 4'd{row[0]}; f = {isa.NF*32}'h{flat:x}; end"
                  f"  // {isa.OPNAMES[row[0]]}")
    pg += ["            default: ;", "        endcase", "    end", "endmodule", ""]
    parts.append("\n".join(pg))
    with open(os.path.join(out, "mos_chip_rom.sv"), "w") as f:
        f.write("\n".join(parts))
    P.update(wrom_bank_aw=wrom_bank_aw, rom_words=dict(W=len(W), K=len(K), RQ=len(RQ), LROM=len(lw), CROM=len(img.crom), PROG=len(img.prog)),
             ops=sorted({isa.OPNAMES[p[0]] for p in img.prog}))
    return P


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "gen"))
    ap.add_argument("--wrom-bank-aw", type=int, default=None, help="weight-ROM bank address bits (0 = monolithic)")
    a = ap.parse_args()
    img = pickle.load(open(a.image, "rb"))
    P = generate(img, a.out, a.wrom_bank_aw)
    print({k: v for k, v in P.items()})


if __name__ == "__main__":
    main()
