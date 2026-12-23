#!/usr/bin/env python3
"""Independent check of ant_stub.py plans against the result DEF: every stub against all other nets' shapes (SHORT /
spacing < 0.14 um), against its own net's metal (selfspace: notches, holes) and against itself (selfnotch). Empty output = clean.
  python ant_check.py <ant_stub.py> <result.def> <merged.lef> <plan.tsv>...   (reuses the planner's DEF/LEF parser)"""
import collections
import os
import sys
src = open(sys.argv[1]).read()
src = src[:src.index("def clear(")]
DEF, LEF, plans = sys.argv[2], sys.argv[3], sys.argv[4:]
sys.argv = ["x", DEF, os.devnull, LEF, "/dev/null"]
g = {}
exec(compile(src, "ant_stub", "exec"), g)
G, SP, HALF = g["G"], g["SP"], g["HALF"]
def hits(net, r, grid, sp, at=None, own=()):
    out = set()
    for i in range((r[0]) // G - 1, (r[2]) // G + 2):
        for j in range((r[1]) // G - 1, (r[3]) // G + 2):
            for n, q in grid.get((i, j), []):
                if True:
                    dx, dy = max(q[0] - r[2], r[0] - q[2], 0), max(q[1] - r[3], r[1] - q[3], 0)
                    ov = q[0] < r[2] and r[0] < q[2] and q[1] < r[3] and r[1] < q[3]
                    if n != net and (ov or dx*dx+dy*dy < sp*sp):
                        out.add((n, "SHORT" if ov or (dx == 0 and dy == 0) else "space", q))
                    elif n == net and at and dx*dx+dy*dy < sp*sp and not inside(q, own, not (dx or dy)) and ((dx or dy) or not (q[0] <= at[0] <= q[2] and q[1] <= at[1] <= q[3])):
                        out.add((n, "selfspace", q))
    return out
inside0 = lambda q, own: any(o[0] <= q[0] and q[2] <= o[2] and o[1] <= q[1] and q[3] <= o[3] for o in own)
STUBS = collections.defaultdict(list)       # net -> [(start, rects)] of every planned stub
def stub_rects(t):
    pts = [tuple(map(int, p.split(","))) for p in t[2].split(";")]
    q = pts[-1]; E = lambda r: (r[0] - 2, r[1] - 2, r[2] + 2, r[3] + 2)
    sg = lambda a, b: (min(a[0], b[0]) - HALF, min(a[1], b[1]) - HALF, max(a[0], b[0]) + HALF, max(a[1], b[1]) + HALF)
    rs = [E(sg(a, b)) for a, b in zip(pts, pts[1:])] + [E((q[0]-160, q[1]-160, q[0]+160, q[1]+160))]
    if t[0] == "W2": rs.append(E((pts[0][0]-160, pts[0][1]-160, pts[0][0]+160, pts[0][1]+160)))
    return pts[0], rs
for pf in plans:
    for l in open(pf):
        t = l.rstrip("\n").split("\t")
        if t[0].startswith("W"): STUBS[g["unesc"](t[1])].append((pf, t[2]) + stub_rects(t))
CUR = [None, None, ()]
within = lambda q, o: o[0] <= q[0] and q[2] <= o[2] and o[1] <= q[1] and q[3] <= o[3]
def inside(q, own, ov=False):
    """q is this stub's own metal, or (when touching) metal of another stub that touches this one"""
    if inside0(q, own): return True
    c = ((q[0] + q[2]) // 2, (q[1] + q[3]) // 2)          # a via of this stub (the parser pads every via generously)
    if c in CUR[2]: return True
    if not ov: return False
    for pf, key, st, rs in STUBS[CUR[0]]:
        if (pf, key) != CUR[1] and any(within(q, r) for r in rs) and any(r[0] <= o[2] and o[0] <= r[2] and r[1] <= o[3] and o[1] <= r[3] for r in rs for o in own):
            return True
    return False
seg = lambda a, b: (min(a[0], b[0]) - HALF, min(a[1], b[1]) - HALF, max(a[0], b[0]) + HALF, max(a[1], b[1]) + HALF)
for pf in plans:
    for l in open(pf):
        t = l.rstrip("\n").split("\t")
        if not t[0].startswith("W"): continue
        net = g["unesc"](t[1]); pts = [tuple(map(int, p.split(","))) for p in t[2].split(";")]
        m2 = t[0] != "W"
        grid = g["grid2"] if m2 else g["grid"]
        res = set(); CUR[0] = net; CUR[1] = (pf, t[2]); CUR[2] = (pts[0], pts[-1]) if t[0] in ("W2", "W4") else (pts[-1],)   # vias the stub adds
        a, b = (160, 130) if m2 else (145, 115)
        q = pts[-1]
        E = lambda r: (r[0] - 2, r[1] - 2, r[2] + 2, r[3] + 2)
        own1 = [E((q[0]-a, q[1]-b, q[0]+a, q[1]+b))] + ([] if m2 else [E(seg(x, y)) for x, y in zip(pts, pts[1:])])
        own2 = [E(seg(x, y)) for x, y in zip(pts, pts[1:])] + [E((q[0]-130, q[1]-160, q[0]+130, q[1]+160))] if m2 else []
        if t[0] == "W2":
            p = pts[0]; own1.append(E((p[0]-160, p[1]-130, p[0]+160, p[1]+130))); own2.append(E((p[0]-130, p[1]-160, p[0]+130, p[1]+160)))
        at = pts[0]
        for x, y in zip(pts, pts[1:]):
            res |= hits(net, seg(x, y), grid, SP, at, own2 if m2 else own1)
        res |= hits(net, (q[0]-a, q[1]-b, q[0]+a, q[1]+b), g["grid"], SP, at, own1)
        if m2:
            res |= hits(net, (q[0]-130, q[1]-160, q[0]+130, q[1]+160), g["grid2"], SP, at, own2)
            if t[0] == "W2":
                p = pts[0]; res |= hits(net, (p[0]-160, p[1]-130, p[0]+160, p[1]+130), g["grid"], SP)
        sg = [seg(x, y) for x, y in zip(pts, pts[1:])]
        pad = (q[0]-130, q[1]-160, q[0]+130, q[1]+160) if m2 else (q[0]-a, q[1]-b, q[0]+a, q[1]+b)
        sp0 = pts[0]
        spad = [((sp0[0]-130, sp0[1]-160, sp0[0]+130, sp0[1]+160), r) for r in sg[1:]] if t[0] == "W2" else \
               [((sp0[0]-140, sp0[1]-185, sp0[0]+140, sp0[1]+185), r) for r in sg[1:]] if t[0] == "W4" else []
        for u, v in [(pad, r) for r in sg[:-1]] + spad + [(sg[i], sg[j]) for i in range(len(sg)) for j in range(i + 2, len(sg))]:
            dx, dy = max(u[0] - v[2], v[0] - u[2], 0), max(u[1] - v[3], v[1] - u[3], 0)
            if (dx or dy) and dx * dx + dy * dy < SP * SP:
                res.add((net, "selfnotch", v))
        for n, k, r in sorted(res, key=lambda x: x[1]):
            print(pf.split("/")[-1], t[0], t[1], t[2], k, n, r, sep="\t")
