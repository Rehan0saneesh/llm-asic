#!/usr/bin/env python3
"""Power/ground short check of a finished layout, on the metal of the GDS (KLayout Python, no PDK deck needed).

Traces li1..met5 + vias of the whole GDS and looks up the net under every VDD and VSS strap of the DEF's SPECIALNETS.
Exit code 1 if a net carries both, or if no straps were found. Run it after every route / ECO: the router's DRC, STA
and gate-level simulation cannot see a supply short (the ECO's probe_p_8 / probec_p_8 cells caused one).

  python check_pg_short.py 6_final.gds 6_final.def [top]      (~3-8 min, ~5 GB; python with the `klayout` module)
"""
import collections
import re
import sys

import klayout.db as k

STACK = [("li1", 67, 20), ("mcon", 67, 44), ("met1", 68, 20), ("via", 68, 44), ("met2", 69, 20), ("via2", 69, 44),
         ("met3", 70, 20), ("via3", 70, 44), ("met4", 71, 20), ("via4", 71, 44), ("met5", 72, 20)]
SEG = re.compile(r"(met[145]) (\d+) .*?\( (-?\d+) (-?\d+) \) \( (\S+) (\S+) \)")


def straps(path):
    """{net: [(layer, x, y)]} midpoints of the met1/met4/met5 wires in SPECIALNETS (DEF units, 1000/um = GDS dbu)."""
    pts, net, on = collections.defaultdict(list), None, False
    for line in open(path):
        if line.startswith("SPECIALNETS"):
            on = True
        elif line.startswith("END SPECIALNETS"):
            break
        elif on:
            if line.lstrip().startswith("- "):
                net = line.split()[1]
            m = SEG.search(line)
            if m and int(m[2]) > 0:
                x1, y1 = int(m[3]), int(m[4])
                x2, y2 = (x1 if m[5] == "*" else int(m[5])), (y1 if m[6] == "*" else int(m[6]))
                pts[net].append((m[1], (x1 + x2) // 2, (y1 + y2) // 2))
    return pts


def main(gds, deff, top="mos_caravel_core"):
    ly = k.Layout()
    ly.read(gds)
    if abs(ly.dbu - 0.001) > 1e-9:
        sys.exit(f"unexpected GDS dbu {ly.dbu}")
    l2n = k.LayoutToNetlist(k.RecursiveShapeIterator(ly, ly.cell(top), []))
    layers = {n: l2n.make_layer(ly.layer(a, b), n) for n, a, b in STACK}
    for n in layers.values():
        l2n.connect(n)
    for (a, _, _), (b, _, _) in zip(STACK, STACK[1:]):
        l2n.connect(layers[a], layers[b])
    l2n.extract_netlist()
    pts, found = straps(deff), {}
    for net in ("VDD", "VSS"):
        c = collections.Counter()
        for lay, x, y in pts[net]:
            p = l2n.probe_net(layers[lay], k.Point(x, y))
            c[p.expanded_name() if p else None] += 1
        found[net] = set(c) - {None}
        print(f"{net}: {len(pts[net])} straps -> nets {dict(c)}")
    if not found["VDD"] or not found["VSS"]:
        print("PG CHECK FAIL: no strap metal found")
        return 1
    short = found["VDD"] & found["VSS"]
    print("PG CHECK FAIL: VDD-VSS short on " + ", ".join(sorted(short)) if short else "PG CHECK OK: no VDD-VSS short")
    return 1 if short else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
