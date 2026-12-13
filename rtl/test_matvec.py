#!/usr/bin/env python3
"""
Generate hardwired matvec RTL with weights2rtl, simulate in Verilator, check bit-exact against the
golden numerics, then synthesize with Yosys and report transistor estimates (stat -tech cmos).

  .venv/bin/python rtl/test_matvec.py                 # default sweep
  .venv/bin/python rtl/test_matvec.py --no-synth
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mos import numerics as nx  # noqa: E402
from mos.weights2rtl import generate  # noqa: E402

BUILD = ROOT / "rtl" / "build"
TB = ROOT / "rtl" / "tb_matvec.sv"


def make_layer(out_n: int, in_n: int, seed: int):
    rng = np.random.default_rng(seed)
    w = rng.normal(0, 1 / np.sqrt(in_n), (out_n, in_n)).astype(np.float32)
    wq, s_w = nx.quantize_weights(w)
    return layer_from_q(wq, s_w, rng)


def layer_from_q(wq: np.ndarray, s_w: np.ndarray, rng, s_x: float = 1 / 32):
    """Hardwire given INT4 weights + per-row scales; output scale calibrated on random INT8 inputs."""
    in_n = wq.shape[1]                                     # static activation scale
    xs = rng.integers(nx.A_MIN, nx.A_MAX + 1, (256, in_n))
    yf = (wq * s_w[:, None]) @ (xs.T * s_x)          # calibrate output scale
    s_y = np.percentile(np.abs(yf), 99.9) / 127
    m, sh = nx.requant_multipliers(s_w, s_x, s_y)
    return wq, m, sh, rng


def layer_from_qk(wq: np.ndarray, k: np.ndarray, s_unit: np.ndarray, rng, s_x: float = 1 / 32):
    """Hardwire given INT4 weights + UINT8 group multipliers + per-row unit scale (real ROM contents)."""
    xs = rng.integers(nx.A_MIN, nx.A_MAX + 1, (256, wq.shape[1]))
    yf = nx.dequant_grouped(wq, k, s_unit) @ (xs.T * s_x)
    s_y = np.percentile(np.abs(yf), 99.9) / 127
    m, sh = nx.requant_multipliers(s_unit, s_x, s_y)
    return wq, k, m, sh, rng


def layer_grouped(w: np.ndarray, g: int, rng, s_x: float = 1 / 32):
    """Grouped two-level-scale layer from float weights; output scale calibrated on random INT8 inputs."""
    wq, k, s_unit = nx.quantize_weights_grouped(w, g)
    xs = rng.integers(nx.A_MIN, nx.A_MAX + 1, (256, w.shape[1]))
    yf = nx.dequant_grouped(wq, k, s_unit) @ (xs.T * s_x)
    s_y = np.percentile(np.abs(yf), 99.9) / 127
    m, sh = nx.requant_multipliers(s_unit, s_x, s_y)
    return wq, k, m, sh, rng


def run(out_n: int, in_n: int, style: str, lanes: int, nv: int, synth: bool, seed: int = 0,
        synth_timeout: int = 900, layer=None, name: str | None = None, build: Path | None = None) -> dict:
    name = name or f"mv_{style}_{out_n}x{in_n}" + (f"_l{lanes}" if style == "rom" else "")
    d = (build or BUILD) / name
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    layer = layer or make_layer(out_n, in_n, seed)
    if len(layer) == 5:                                  # grouped: (wq, k, m, sh, rng)
        wq, k, m, sh, rng = layer
    else:
        (wq, m, sh, rng), k = layer, None
    sv, info = generate(name, wq, m, sh, style, lanes, k=k)
    (d / f"{name}.sv").write_text(sv)

    # test vectors: random + extremes (saturation, all-min, all-max)
    xs = rng.integers(nx.A_MIN, nx.A_MAX + 1, (nv, in_n))
    xs[0] = nx.A_MAX
    xs[1] = nx.A_MIN
    xs[2] = 0
    with open(d / "x.hex", "w") as f:
        for v in xs:
            f.write("".join(f"{int(b) & 0xFF:02x}" for b in v[::-1]) + "\n")

    vl = ["verilator", "--binary", "--timing", "-j", "4", "-Wno-fatal", "-Wall", "-Wno-DECLFILENAME",
          "-Wno-UNUSEDSIGNAL", f"+define+DUT={name}", f"+define+IN={in_n}", f"+define+OUT={out_n}",
          f"+define+NV={nv}", "--top-module", "tb", str(TB), f"{name}.sv"]
    r = subprocess.run(vl, cwd=d, capture_output=True, text=True)
    if r.returncode:
        print(r.stdout[-3000:], r.stderr[-3000:])
        raise SystemExit(f"verilator build failed for {name}")
    warns = len(re.findall(r"%Warning", r.stderr))
    subprocess.run(["./obj_dir/Vtb"], cwd=d, check=True, capture_output=True)

    lines = (d / "y.hex").read_text().split("\n")
    mism, cycles = 0, None
    for v, line in zip(xs, lines):
        h, cyc = line.split()
        yi = int(h, 16)
        got = np.array([((yi >> (8 * k)) & 0xFF) for k in range(out_n)], dtype=np.uint8).view(np.int8)
        exp = nx.matvec(wq, v, m, sh) if k is None else nx.matvec_grouped(wq, k, v, m, sh)
        mism += int((got != exp).sum())
        cycles = int(cyc)
    res = {"name": name, **info, "vectors": nv, "mismatches": mism, "sim_cycles": cycles, "lint_warnings": warns,
           "weights": out_n * in_n, "nonzero_w": int((wq != 0).sum())}

    if synth:
        # -noabc + one fast ABC pass: full ABC on large constant networks runs for hours
        ys = (f"read_verilog -sv {name}.sv; synth -flatten -noabc -top {name}; "
              f"abc -fast -g AND,NAND,OR,NOR,XOR,XNOR,MUX; opt_clean; stat -tech cmos")
        try:
            subprocess.run(["yosys", "-q", "-p", ys, "-l", "synth.log"], cwd=d, capture_output=True, text=True,
                           timeout=synth_timeout)
            log = (d / "synth.log").read_text()
            t = re.findall(r"Estimated number of transistors:\s+(\d+)", log)
            res["transistors"] = int(t[-1]) if t else None
        except subprocess.TimeoutExpired:
            res["transistors"] = None
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-synth", action="store_true")
    ap.add_argument("--nv", type=int, default=200)
    a = ap.parse_args()
    cfgs = [  # (out, in, style, lanes)
        (16, 16, "const", 0),
        (16, 16, "rom", 4),
        (64, 64, "const", 0),
        (64, 64, "rom", 8),
        (64, 64, "rom", 16),
    ]
    print(f"{'unit':<22}{'cycles':>7}{'vectors':>9}{'mismatch':>9}{'warn':>6}{'transistors':>13}{'T/weight':>10}")
    ok = True
    for o, i, s, l in cfgs:
        r = run(o, i, s, l, a.nv, not a.no_synth)
        t = r.get("transistors")
        print(f"{r['name']:<22}{r['sim_cycles']:>7}{r['vectors']:>9}{r['mismatches']:>9}{r['lint_warnings']:>6}"
              f"{(t if t else '-'):>13}{(f'{t / r['weights']:.1f}' if t else '-'):>10}")
        ok &= r["mismatches"] == 0
    print("\nALL BIT-EXACT" if ok else "\nMISMATCHES FOUND")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
