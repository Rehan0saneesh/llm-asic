#!/usr/bin/env python3
"""
Step 1: build + verify the Tiny Tapeout version of the hardwired 16x16 matvec.
  - generates the core (mos_core) from the same seeded layer as rtl/test_matvec.py
  - simulates the full pin-level protocol in Verilator, checks bit-exact vs mos/numerics.py
  - writes src/ (core + wrapper) ready for the physical-design flows in flow/
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "rtl"))
from mos import numerics as nx  # noqa: E402
from mos.weights2rtl import generate  # noqa: E402
from test_matvec import make_layer  # noqa: E402

N, LANES, NV, SEED = 16, 4, 100, 0


def main() -> None:
    sys.exit(0 if build(HERE / "src", HERE / "sim", make_layer(N, N, SEED)) else 1)


def build(src: Path, sim: Path, layer) -> bool:
    """Generate core from (wq, m, sh, rng), copy wrapper, run the pin-level sim. True if bit-exact + lint clean."""
    src.mkdir(parents=True, exist_ok=True)
    if len(layer) == 5:                     # grouped (wq, k, m, sh, rng)
        wq, k, m, sh, rng = layer
    else:
        (wq, m, sh, rng), k = layer, None
    sv, info = generate("mos_core", wq, m, sh, "rom", LANES, latch_x=False, k=k)
    (src / "mos_core.sv").write_text(sv)
    shutil.copy(HERE / "tt_um_mos_matvec.sv", src / "tt_um_mos_matvec.sv")
    np.savez(src / "weights.npz", wq=wq, m=m, sh=sh)

    shutil.rmtree(sim, ignore_errors=True)
    sim.mkdir()
    xs = rng.integers(nx.A_MIN, nx.A_MAX + 1, (NV, N))
    xs[0], xs[1], xs[2] = nx.A_MAX, nx.A_MIN, 0
    (sim / "x.hex").write_text("".join("".join(f"{int(b) & 0xFF:02x}" for b in v[::-1]) + "\n" for v in xs))

    lint = ["verilator", "--lint-only", "-Wall", "-Wno-DECLFILENAME", "--top-module", "tt_um_mos_matvec",
            str(src / "mos_core.sv"), str(src / "tt_um_mos_matvec.sv")]
    r = subprocess.run(lint, capture_output=True, text=True)
    warns = [l for l in r.stderr.splitlines() if l.startswith("%Warning") or l.startswith("%Error")]

    vl = ["verilator", "--binary", "--timing", "-j", "4", "-Wno-fatal", f"+define+NV={NV}", "--top-module", "tb_tt",
          str(HERE / "tb_tt.sv"), str(src / "mos_core.sv"), str(src / "tt_um_mos_matvec.sv")]
    r = subprocess.run(vl, cwd=sim, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-3000:])
        raise SystemExit("build failed")
    subprocess.run(["./obj_dir/Vtb_tt"], cwd=sim, check=True, capture_output=True)

    mism, waits = 0, []
    for v, line in zip(xs, (sim / "y.hex").read_text().split("\n")):
        h, w = line.split()
        yi = int(h, 16)
        got = np.array([(yi >> (8 * k)) & 0xFF for k in range(N)], dtype=np.uint8).view(np.int8)
        exp = nx.matvec(wq, v, m, sh) if k is None else nx.matvec_grouped(wq, k, v, m, sh)
        mism += int((got != exp).sum())
        waits.append(int(w))
    print(f"core: {info}")
    print(f"lint (-Wall) on wrapper+core: {len(warns)} warnings" + ("".join("\n  " + w for w in warns[:5])))
    print(f"pin-level sim: {NV} vectors x {N} outputs, mismatches = {mism}, START->DONE = {max(waits)} clk")
    return mism == 0 and not warns


if __name__ == "__main__":
    main()
