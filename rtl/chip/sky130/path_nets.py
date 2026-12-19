#!/usr/bin/env python3
"""Name the logic on timing paths of the flat routed netlist: for each path in an OpenSTA report (report_checks),
list the instances' named output nets (RTL signal names survive on many nets, e.g. u_chip.u_vec.t_c[2]) with the
arrival time there, so a path can be traced back to its RTL.

  python path_nets.py corners.log 6_final.v [--all]      # --all: also print unnamed (_NNN_) nets
"""
import argparse
import re


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("report")
    ap.add_argument("netlist")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    paths, cur = [], None
    for line in open(a.report):
        if line.startswith("Startpoint:"):
            cur = dict(start=line.split(":", 1)[1].strip(), pins=[], slack=None, corner="")
            paths.append(cur)
        elif cur is not None:
            if line.startswith("Endpoint:"):
                cur["end"] = line.split(":", 1)[1].strip()
            elif line.startswith("Corner:"):
                cur["corner"] = line.split(":", 1)[1].strip()
            m = re.search(r"^\s*\S+\s+(-?[\d.]+)\s+[\^v]\s+(_\d+_)/\w+", line)
            if m:
                cur["pins"].append((m.group(2), float(m.group(1))))
            m = re.search(r"(-?[\d.]+)\s+slack", line)
            if m and cur["slack"] is None:
                cur["slack"] = float(m.group(1))
    want = {i for p in paths for i, _ in p["pins"]}
    out = {}
    buf = ""
    for line in open(a.netlist):
        buf += line
        if ";" in line:
            m = re.match(r"\s*(\S+)\s+(\S+)\s*\(", buf)
            if m and m.group(2) in want:
                nets = [n.strip() for p, n in re.findall(r"\.(\w+)\(([^)]*)\)", buf) if p in ("Q", "X", "Y", "Z")]
                out[m.group(2)] = (m.group(1).replace("sky130_fd_sc_hd__", ""), nets)
            buf = ""
    for p in paths:
        print(f"PATH {p['corner']} slack {p['slack']}  {p['start']} -> {p.get('end', '?')}")
        for i, t in p["pins"]:
            cell, nets = out.get(i, ("?", []))
            for n in nets:
                if a.all or not re.fullmatch(r"_\d+_", n):
                    print(f"  {t:8.2f}  {n.lstrip(chr(92))}  ({cell})")


if __name__ == "__main__":
    main()
