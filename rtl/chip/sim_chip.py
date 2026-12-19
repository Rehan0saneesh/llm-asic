#!/usr/bin/env python3
"""
Verify the MoS chip RTL against the golden executor (mos/chip/isa.py) with Verilator.
  python rtl/chip/sim_chip.py IMAGE.pkl [--ntok 64] [--trace 2] [--text "..."]
Generates gen/ from the image, builds the testbench, runs a token sequence, and checks
  (1) VMEM after every instruction of the first --trace tokens is identical,
  (2) every next-token output is identical.
"""
from __future__ import annotations

import argparse
import os
import pickle
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from mos.chip import isa  # noqa: E402
from rtl.chip.gen_chip import generate  # noqa: E402

SRC = ["mos_lib.sv", "mos_matvec.sv", "mos_vec.sv", "mos_conv.sv", "mos_ssm.sv", "mos_attn.sv", "mos_router.sv",
       "mos_chip.sv"]


def build(gen: str, bdir: str, dpi: bool = False, sram: int = 0, pipe: int = 0) -> str:
    os.makedirs(bdir, exist_ok=True)
    cmd = ["verilator", "--binary", "--timing", "-j", "4", "-O2", "--x-assign", "0", "--x-initial", "0",
           "-Wno-WIDTH", "-Wno-UNUSEDSIGNAL", "-Wno-UNUSEDPARAM", "-Wno-CASEINCOMPLETE", "-Wno-SYNCASYNCNET",
           "-Wno-ALWCOMBORDER", "-Wno-UNOPTFLAT",
           "--top-module", "tb_chip", "-I" + gen, "--Mdir", bdir, "-o", "Vtb"]
    cmd += [f"+define+TB_PIPE={int(pipe)}"]
    if sram:                                            # VMEM in SKY130 SRAM macros (mos_chip VM_SRAM = 1 / 2)
        cmd += [f"+define+TB_VM_SRAM={sram}", "-Wno-MULTIDRIVEN", "-Wno-LATCH"]
    src = SRC + (["sky130/sim/sky130_sram_2kbyte_1rw1r_32x512_8.sv", "sky130/mos_vmem_sram.sv"] if sram else [])
    cmd += [os.path.join(HERE, s) for s in src] + [os.path.join(gen, "mos_chip_rom.sv"), os.path.join(HERE, "tb_chip.sv")]
    if dpi:
        cmd += [os.path.join(HERE, "dpi", "mos_rom_dpi.cpp"), "-CFLAGS", "-O2"]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stdout[-5000:], r.stderr[-8000:]); raise SystemExit("verilator build failed")
    print(f"verilator build {time.time()-t0:.0f}s")
    return os.path.join(bdir, "Vtb")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--ntok", type=int, default=64)
    ap.add_argument("--trace", type=int, default=2)
    ap.add_argument("--tokens", default=None, help="comma separated token ids (default: random)")
    ap.add_argument("--build", default=os.path.join(HERE, "build"))
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--dpi", action="store_true", help="behavioral DPI/readmem ROMs (large models)")
    ap.add_argument("--sram", action="store_const", const=2, default=0,
                    help="VMEM in SKY130 SRAM macros, 3-clock step with registered read (the Caravel build)")
    ap.add_argument("--sram2", dest="sram", action="store_const", const=1,
                    help="VMEM in SRAM macros, 2-clock step (the first routed layout, c7f637c/70ec804)")
    ap.add_argument("--dump", action="store_true", help="write VMEM after token 0 and diff it against the golden")
    ap.add_argument("--pipe", action="store_true", help="mos_chip PIPE = 1 (extra pipeline registers)")
    ap.add_argument("--sampler", action="store_true", help="add the Gumbel-max sampler to the image (isa.add_sampler)")
    ap.add_argument("--temp", type=int, default=0, help="sampling temperature tq = T * 16 (needs --sampler)")
    a = ap.parse_args()
    a.build = os.path.abspath(a.build)
    import __main__
    from mos.chip.build_nemotron import LazyTensor
    __main__.LazyTensor = LazyTensor                    # images pickled by `python -m mos.chip.build_nemotron`
    img = pickle.load(open(a.image, "rb"))
    if a.sampler:
        isa.add_sampler(img)
    gen = os.path.join(a.build, "gen")
    if a.dpi:
        from rtl.chip.gen_chip_dpi import generate as generate_dpi
        P = generate_dpi(img, a.build)
    else:
        P = generate(img, gen)
    exe = os.path.join(a.build, "obj", "Vtb") if a.no_build else build(gen, os.path.join(a.build, "obj"), a.dpi, a.sram, a.pipe)
    vocab = img.tensors[img.tid("embed")].shape[0]
    toks = ([int(t) for t in a.tokens.split(",")] if a.tokens else
            list(np.random.default_rng(0).integers(0, vocab, a.ntok)))[: a.ntok]
    run = os.path.join(a.build, "run"); os.makedirs(run, exist_ok=True)
    with open(os.path.join(run, "tokens.hex"), "w") as f:
        f.write("\n".join(f"{t:x}" for t in toks) + "\n")
    t0 = time.time()
    r = subprocess.run([exe, f"+NTOK={len(toks)}", f"+TRACE={a.trace}", f"+TEMP={a.temp}"] + (["+DUMP"] if a.dump else []), cwd=run,
                       capture_output=True, text=True)
    print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-2000:], f"({time.time()-t0:.0f}s)")
    out = [tuple(map(int, l.split())) for l in open(os.path.join(run, "out_tokens.txt"))]

    # golden: one pass -> next tokens, VMEM checksum per token, VMEM after every instruction of the first tokens
    chip = isa.Chip(img, topk_max=8); chip.reset(); chip.temp = a.temp
    gold, gck, gtr = [], [], []
    for n, t in enumerate(toks[: len(out)]):
        chip.trace = [] if n < a.trace else None
        gold.append(chip.step(t))
        if chip.trace:
            gtr += chip.trace
        v = (chip.vm & 0xFFFF).astype(np.uint64)
        gck.append(int((v * np.arange(1, len(v) + 1, dtype=np.uint64)).sum(dtype=np.uint64)))
    ok = True
    if a.trace:
        lines = open(os.path.join(run, "trace.txt")).read().split("\n")
        i, k = 0, 0
        while i < len(lines) and lines[i].startswith("T"):
            _, tn, _, pc = lines[i].split()
            vm = np.array([int(x) for x in lines[i + 1:i + 1 + img.vmem_words]])
            i += 1 + img.vmem_words
            gpc, gop, gvm = gtr[k]
            if int(pc) != gpc or not np.array_equal(vm, gvm):
                bad = np.nonzero(vm != gvm)[0]
                inv = {v[0]: kk for kk, v in img.meta["vmap"].items()}
                where = [(int(b), max((s_ for s_ in inv if s_ <= b), default=0)) for b in bad[:6]]
                print(f"TRACE MISMATCH token {tn} pc {pc} (golden pc {gpc} {gop}): {len(bad)} words differ, first "
                      f"{[(b, inv.get(s_), int(vm[b]), int(gvm[b])) for b, s_ in where]}")
                ok = False
                break
            k += 1
        if ok:
            print(f"trace: {k} instruction snapshots of VMEM ({img.vmem_words} words each) identical")
    if a.dump:
        rv = np.concatenate([np.array([int(x, 16) for x in open(os.path.join(run, f)).read().split()
                                       if not x.startswith("//")]) for f in ("vm16_t0.hex", "vm8_t0.hex")])
        rv = np.where(rv[:img.r8] >= 32768, rv[:img.r8] - 65536, rv[:img.r8]).tolist() + \
            [v - 256 if v >= 128 else v for v in rv[img.r8:]]
        rv = np.array(rv)
        g0 = isa.Chip(img, topk_max=8); g0.reset(); g0.temp = a.temp; g0.step(toks[0])
        bad = np.nonzero(rv != g0.vm)[0]
        regs = {}
        for b in bad:
            nm = max(((v[0], k) for k, v in img.meta["vmap"].items() if v[0] <= b), default=(0, "?"))[1]
            regs.setdefault(nm, []).append(int(b))
        print("VMEM diff after token 0:", {k: (len(v), v[:3], [(int(rv[i]), int(g0.vm[i])) for i in v[:3]])
                                            for k, v in regs.items()})
    nck = sum(int(g != o[2]) for g, o in zip(gck, out))
    print(f"VMEM checksum after each token: {len(out) - nck}/{len(out)} identical")
    ok &= nck == 0
    rtl_toks = [o[0] for o in out]
    nm = sum(int(x != y) for x, y in zip(rtl_toks, gold))
    ok &= nm == 0 and len(rtl_toks) == len(gold)
    cyc = [o[1] for o in out]
    print(f"tokens: {len(rtl_toks)} outputs, mismatches vs golden = {nm}; cycles/token mean {np.mean(cyc):.0f} "
          f"max {max(cyc)}")
    print("BIT-EXACT" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
