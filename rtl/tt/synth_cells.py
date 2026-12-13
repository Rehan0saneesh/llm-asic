#!/usr/bin/env python3
"""
Step 2 (pre-layout): map the Tiny Tapeout design onto REAL standard cells with Yosys + ABC and report
cell area and logic delay for SKY130 (sky130_fd_sc_hd, TT corner) and ASAP7 (7nm predictive, RVT TT),
then project ASAP7 -> a theoretical 3nm node.

This runs without OpenROAD. Numbers are pre-placement: no wire load, no clock tree, no hold fixing.
The full place-and-route (flow/) refines them.
"""
from __future__ import annotations

import gzip
import json
import re
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAT = Path.home() / "eda/orfs/flow/platforms"
OUT = HERE / "synth"
SRC = [HERE / "src/mos_core.sv", HERE / "src/tt_um_mos_matvec.sv"]
TOP = "tt_um_mos_matvec"

ABC_SCRIPT = """strash
dch
map -B 0.9
topo
stime -c
buffer -c
upsize -c
dnsize -c
stime -p
"""

NODES = {
    "sky130": dict(libs=[PLAT / "sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib"], period_ps=20000,
                   dont_use=["*probe*", "*lpflow*", "*clkdly*", "*dlygate*", "*dlymetal*"]),
    "asap7": dict(libs=[PLAT / f"asap7/lib/NLDM/asap7sc7p5t_{n}" for n in
                        ["AO_RVT_TT_nldm_211120.lib.gz", "INVBUF_RVT_TT_nldm_220122.lib.gz",
                         "OA_RVT_TT_nldm_211120.lib.gz", "SIMPLE_RVT_TT_nldm_211120.lib.gz",
                         "SEQ_RVT_TT_nldm_220123.lib"]], period_ps=1000,
                  dont_use=["*x1p*_ASAP7*", "*xp*_ASAP7*", "SDF*", "ICG*"]),
}

# Tiny Tapeout SKY130 tile (1x1) = 161.00 x 111.52 um; usable placement area is lower after power straps.
TT_TILE_UM2 = 161.0 * 111.52


def prep_libs(node: str) -> list[Path]:
    d = OUT / node / "lib"
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for lib in NODES[node]["libs"]:
        dst = d / lib.name.removesuffix(".gz")
        if not dst.exists():
            if lib.suffix == ".gz":
                with gzip.open(lib, "rb") as fi, open(dst, "wb") as fo:
                    shutil.copyfileobj(fi, fo)
            else:
                shutil.copy(lib, dst)
        out.append(dst)
    return out


def run(node: str) -> dict:
    cfg = NODES[node]
    libs = prep_libs(node)
    d = OUT / node
    (d / "abc.script").write_text(ABC_SCRIPT)
    lib_args = " ".join(f"-liberty {l}" for l in libs)
    dont = " ".join(f"-dont_use {c}" for c in cfg["dont_use"])
    reads = "; ".join(f"read_liberty -lib {l}" for l in libs)
    ys = (f"{reads}; read_verilog -sv {' '.join(map(str, SRC))}; synth -flatten -top {TOP}; "
          f"dfflegalize -cell $_DFF_PN0_ 01 -cell $_DFF_PN1_ 01 -cell $_DFF_P_ 01; "
          f"dfflibmap {lib_args} {dont}; opt_clean; "
          f"abc {lib_args} {dont} -D {cfg['period_ps']} -script {d / 'abc.script'}; "
          f"opt_clean; hilomap -singleton -hicell {'sky130_fd_sc_hd__conb_1 HI -locell sky130_fd_sc_hd__conb_1 LO' if node == 'sky130' else 'TIEHIx1_ASAP7_75t_R H -locell TIELOx1_ASAP7_75t_R L'}; "
          f"stat {lib_args}; tee -o {d / 'stat.json'} stat -json {lib_args}; "
          f"write_verilog -noattr {d / (TOP + '_netlist.v')}")
    r = subprocess.run(["yosys", "-p", ys, "-l", str(d / "yosys.log")], capture_output=True, text=True)
    log = (d / "yosys.log").read_text()
    if r.returncode:
        raise SystemExit(f"[{node}] yosys failed:\n" + "\n".join(log.splitlines()[-25:]))
    st = json.loads((d / "stat.json").read_text())["modules"]
    st = next(iter(st.values()))
    types = st["num_cells_by_type"]
    area, cells = float(st["area"]), int(st["num_cells"])
    seq = sum(v for c, v in types.items() if "df" in c.lower())
    delays = [float(x) for x in re.findall(r"Delay\s*=\s*([\d.]+)\s*ps", log)]
    unmapped = [c for c in types if c.startswith("$") and c != "$scopeinfo"]
    return {"node": node, "cell_area_um2": area, "cells": cells, "logic_delay_ps": max(delays) if delays else None,
            "flops": seq, "seq_area_um2": float(st["sequential_area"]),
            "unmapped_generic_cells": len(unmapped)}


# Projection ASAP7 -> "3nm-class". ASAP7 is a predictive 7nm-class PDK; published foundry figures
# put N5 at ~1.8x and N3 at ~1.6x logic density over the previous node (~2.9x over 7nm-class), and
# ~15% + ~10-15% speed at iso-power per step. These are EST scaling factors, not a real 3nm PDK.
N3_DENSITY_X = 2.9
N3_SPEED_X = 1.3


def main() -> None:
    OUT.mkdir(exist_ok=True)
    res = {n: run(n) for n in NODES}
    a7 = res["asap7"]
    res["n3_projected"] = {"node": "3nm (projected from ASAP7)", "cell_area_um2": a7["cell_area_um2"] / N3_DENSITY_X,
                           "cells": a7["cells"], "logic_delay_ps": (a7["logic_delay_ps"] or 0) / N3_SPEED_X,
                           "flops": a7["flops"], "unmapped_generic_cells": a7["unmapped_generic_cells"]}
    (OUT / "summary.json").write_text(json.dumps(res, indent=2))
    print(f"{'node':<28}{'cells':>7}{'flops':>7}{'cell area':>14}{'logic delay':>13}{'~fmax':>10}{'unmapped':>10}")
    for r in res.values():
        dly = r["logic_delay_ps"]
        fmax = f"{1e6 / dly:,.0f} MHz" if dly else "-"
        print(f"{r['node']:<28}{r['cells']:>7}{r['flops']:>7}{r['cell_area_um2']:>11,.1f} um²"
              f"{(f'{dly:,.0f} ps' if dly else '-'):>13}{fmax:>10}{r['unmapped_generic_cells']:>10}")
    s = res["sky130"]["cell_area_um2"]
    print(f"\nSKY130 cell area vs one Tiny Tapeout tile ({TT_TILE_UM2:,.0f} um²): {100 * s / TT_TILE_UM2:.0f}% "
          f"-> at ~60% placement utilisation needs ~{s / 0.6 / TT_TILE_UM2:.1f} tiles")


if __name__ == "__main__":
    main()
