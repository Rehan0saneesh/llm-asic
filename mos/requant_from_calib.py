"""
Calibration -> hardwired per-row requant constants (M, SH) for every ROM tensor.

  python -m mos.requant_from_calib ROM_DIR CALIB_JSON

For tensor t with per-row unit scale s_unit[r] (ROM image), static INT8 input scale s_x and output scale s_y
(calib.json, absmax/127 from experiments/calibrate_nemotron.py):  M[r] / 2^SH[r] ~= s_unit[r] * s_x / s_y
(numerics.requant_multipliers). Writes rom/die{N}.requant: per row little-endian uint16 M + uint8 SH (3 bytes),
and adds requant_offset / calib_source to each manifest entry.
Experts that received no calibration tokens use the widest s_x / s_y seen among their layer's experts.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import defaultdict

import numpy as np

from mos.numerics import M_BITS, SH_MAX, requant_multipliers


def main() -> None:
    rom, calib_path = sys.argv[1], sys.argv[2]
    man = json.load(open(os.path.join(rom, "manifest.json")))
    cal = json.load(open(calib_path))["tensors"]
    # widest seen scales per (layer, expert role) for unseen experts
    fb = defaultdict(lambda: {"s_x": 0.0, "s_y": 0.0})
    for n, v in cal.items():
        m = re.match(r"(backbone\.layers\.\d+)\.mixer\.experts\.\d+\.(up|down)_proj", n)
        if m and "s_x" in v and "s_y" in v:
            f = fb[(m.group(1), m.group(2))]
            f["s_x"], f["s_y"] = max(f["s_x"], v["s_x"]), max(f["s_y"], v["s_y"])
    files, stats = {}, dict(tensors=0, rows=0, from_layer_fallback=0, clamped_rows=0, missing=[])
    for n, t in man["tensors"].items():
        c = cal.get(n, {})
        src = "measured"
        if not ("s_x" in c and "s_y" in c):
            m = re.match(r"(backbone\.layers\.\d+)\.mixer\.experts\.\d+\.(up|down)_proj", n)
            if m and fb[(m.group(1), m.group(2))]["s_y"] > 0:
                c, src = fb[(m.group(1), m.group(2))], "layer_fallback"
                stats["from_layer_fallback"] += 1
            else:
                stats["missing"].append(n)                  # e.g. embedding: a lookup, no requant
                continue
        R = t["shape"][0]
        with open(os.path.join(rom, "rom", f"die{t['die']}.scales"), "rb") as f:
            f.seek(t["scale_offset"])
            s_unit = np.frombuffer(f.read(4 * R), dtype="<f4").astype(np.float64)
        r = s_unit * c["s_x"] / max(c["s_y"], 1e-30)
        stats["clamped_rows"] += int((r < np.exp2(M_BITS - 1 - SH_MAX)).sum())
        mm, sh = requant_multipliers(s_unit, c["s_x"], max(c["s_y"], 1e-30))
        rec = np.zeros(R, dtype=[("m", "<u2"), ("sh", "u1")])
        rec["m"], rec["sh"] = mm, sh
        if t["die"] not in files:                       # (setdefault would re-open = truncate every call)
            files[t["die"]] = open(os.path.join(rom, "rom", f"die{t['die']}.requant"), "wb")
        fh = files[t["die"]]
        t["requant_offset"] = fh.tell()
        t["calib_source"] = src
        fh.write(rec.tobytes())
        stats["tensors"] += 1
        stats["rows"] += R
    for fh in files.values():
        fh.close()
    man["requant"] = dict(format="per row: uint16 M (LE) + uint8 SH; y = sat8((acc*M + 2^(SH-1)) >> SH)",
                          calibration=os.path.basename(calib_path), **{k: v for k, v in stats.items() if k != "missing"},
                          no_requant=stats["missing"])
    json.dump(man, open(os.path.join(rom, "manifest.json"), "w"), indent=1)
    print(json.dumps(man["requant"], indent=1)[:1500])


if __name__ == "__main__":
    main()
