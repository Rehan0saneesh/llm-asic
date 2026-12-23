#!/usr/bin/env python3
"""Plan antenna diodes for a finished detailed route without re-routing anything.

For every gate pin in an OpenROAD check_antennas report: a diode_2 goes into a filler cell next to the gate's cell, and a
short met1 stub joins the pin's own L1M1 contact to the diode, so the diode protects the gate from met1 upwards. Every
stub keeps met1 spacing to all other nets' shapes (wires, vias, patches, cell metal). ant_stub.tcl applies the plan.
(OpenROAD 2.0-12381 cannot re-route single nets: its first pass re-routes all of them, which creates new violations.)
  python ant_stub.py <final.def> <antenna report> <merged.lef> <plan.tsv> [max diodes per pin] [name prefix]
Plan lines: X <filler to remove>, D <diode> <x> <y> <net> <orient>, F <filler> <x> <y> <master> <orient>, and   W|W2|W3|W4 <net> <x,y;x,y;...> <diode via x,y>  (W2: met2 path, W3: met2
path from a met2 wire, W4: met2 path from an M2M3 via on a met3 wire; DEF units, nm)
"""
import collections
import itertools
import re
import sys

DEF, RPT, LEF, OUT = sys.argv[1:5]
SITE, HALF, SP, G = 460, 70, 140, 7000
VIA1 = {"L1M1_PR_MR": (145, 115), "L1M1_PR": (145, 115), "L1M1_PR_R": (115, 145), "L1M1_PR_M": (115, 145),
        "L1M1_PR_C": (145, 145), "M1M2_PR": (160, 130), "M1M2_PR_M": (160, 130), "M1M2_PR_MR": (130, 160),
        "M1M2_PR_R": (130, 160)}

# --- LEF: cell size, pin li1/met1 rects, met1 obstructions
size, pins, obs1 = {}, collections.defaultdict(lambda: collections.defaultdict(list)), collections.defaultdict(list)
m = pin = lay = None
for l in open(LEF):
    t = l.split()
    if not t:
        continue
    if t[0] == "MACRO":
        m, pin = t[1], None
    elif t[0] == "SIZE" and m:
        size[m] = (round(float(t[1]) * 1000), round(float(t[3]) * 1000))
    elif t[0] == "PIN":
        pin = t[1]
    elif t[0] == "OBS":
        pin = "OBS"
    elif t[0] == "LAYER":
        lay = t[1]
    elif t[0] == "RECT" and m and pin:
        r = tuple(round(float(x) * 1000) for x in t[1:5])
        if pin == "OBS":
            if lay == "met1":
                obs1[m].append(r)
        else:
            pins[m][pin].append((lay, r))


def place(r, inst):
    """cell-local rect -> chip rect for orientations N, S, FN, FS"""
    (w, h), (x1, y1, x2, y2) = size[inst[0]], r
    if inst[3] in ("S", "FN"):
        x1, x2 = w - x2, w - x1
    if inst[3] in ("S", "FS"):
        y1, y2 = h - y2, h - y1
    return x1 + inst[1], y1 + inst[2], x2 + inst[1], y2 + inst[2]


# --- report: pins to fix with their ratio
need, net, pn, ratio, rlay = collections.OrderedDict(), None, None, 0.0, None
for l in open(RPT):
    if x := re.match(r"Net: (\S+)", l):
        net = x[1]
    elif x := re.match(r"\s+Pin: (\S+)/(\S+) ", l):
        pn = (x[1], x[2])
    elif x := re.match(r"\s+Layer: (\S+)", l):
        rlay = x[1]
    elif x := re.search(r"Partial area ratio:\s+([\d.]+)", l):
        ratio = float(x[1])
    elif "VIOLATED" in l:
        lim = float(re.search(r"ratio:\s+([\d.]+)", l)[1])
        w = 1 if lim < 2600 and ratio < 2700 else 1 + -int(-(ratio * 1.02 - max(lim, 2774)) // 174) if lim < 2600 \
            else max(1, -int(-(ratio * 1.02 - lim) // 174))
        old = need.get(pn, (net, 0, 9, 0))
        need[pn] = (net, max(ratio, old[1]), min(int(rlay[3]), old[2]), max(w, old[3]))

# --- DEF: instances, met1 shapes by net, L1M1 contacts of the nets to fix
unesc = lambda s: s.replace("\\", "")
inst, grid, contacts = {}, collections.defaultdict(list), collections.defaultdict(list)
grid2, lines = collections.defaultdict(list), collections.defaultdict(list)
lines2, vias12 = collections.defaultdict(list), collections.defaultdict(list)
grid3 = collections.defaultdict(list)
lines3, vias23 = collections.defaultdict(list), collections.defaultdict(list)
fixnets = {v[0] for v in need.values()} | {unesc(v[0]) for v in need.values()}
pinnet = {}


def add(net, r, grid=grid):
    for i in range((r[0] - SP) // G, (r[2] + SP) // G + 1):
        for j in range((r[1] - SP) // G, (r[3] + SP) // G + 1):
            grid[i, j].append((net, r))


sec = net = None
comp = re.compile(r"- (\S+) (\S+) .*\( (-?\d+) (-?\d+) \) (\w+)")
wire = re.compile(r"(met[123]|li1) (?:(\d+) )?(?:\+ SHAPE \w+ )?\( (-?\d+) (-?\d+)(?: (\d+))? \)(.*)")
pt_re = re.compile(r"\( (\S+) (\S+)(?: \d+)? \)")


def split_chain(s):
    """a routed DEF statement with a chain of points (OpenROAD writes appended stubs that way:  met1 ( a ) ( b ) ( * y )
    ( x * ) VIA) -> one statement per segment, and the via at the last point"""
    x = re.match(r"(.*?\b(?:met[123]|li1) (?:\d+ )?(?:\+ SHAPE \w+ )?)((?:\( \S+ \S+(?: \d+)? \) ?){2,})(.*)", s)
    if not x:
        yield s
        return
    pts, prev = [], None
    for a, b in pt_re.findall(x[2]):
        prev = (prev[0] if a == "*" else a, prev[1] if b == "*" else b) if prev else (a, b)
        pts.append(prev)
    for k, (a, b) in enumerate(zip(pts, pts[1:])):
        yield f"{x[1]}( {a[0]} {a[1]} ) ( {b[0]} {b[1]} ){' ;' if k == len(pts) - 2 and not x[3].strip(' ;') else ''}"
    if x[3].strip(" ;"):
        yield f"{x[1]}( {pts[-1][0]} {pts[-1][1]} ) {x[3].strip()}"


for s in (t for l in open(DEF) for t in split_chain(l.strip())):
    if s.startswith(("COMPONENTS ", "NETS ", "SPECIALNETS ", "PINS ")):
        sec = s.split()[0]
    elif s.startswith("END "):
        sec = None
    elif sec == "COMPONENTS":
        if x := comp.match(s):
            inst[unesc(x[1])] = (x[2], int(x[3]), int(x[4]), x[5])
    elif sec in ("NETS", "SPECIALNETS"):
        if s.startswith("- "):
            net = unesc(s.split()[1])
        if sec == "NETS" and "ROUTED" not in s and "NEW" not in s:
            for a, b in re.findall(r"\( (\S+) (\S+) \)", s):
                pinnet[unesc(a), b] = net
            continue
        x = wire.search(s)
        if not x:
            # upper-layer paths may still end in a via with met1 metal (none in ORFS DEFs: vias start on the lower layer)
            continue
        ly, wd, x1, y1, e1, rest = x[1], x[2], int(x[3]), int(x[4]), x[5], x[6]
        h = int(wd) // 2 if wd and int(wd) else HALF
        q = re.match(r" \( (\S+) (\S+)(?: (\d+))? \)", rest)
        if q and ly != "li1":
            x2, y2 = (x1 if q[1] == "*" else int(q[1])), (y1 if q[2] == "*" else int(q[2]))
            e = 0 if sec == "SPECIALNETS" else h
            if y1 == y2:
                r = (min(x1, x2) - e, y1 - h, max(x1, x2) + e, y1 + h)
            else:
                r = (x1 - h, min(y1, y2) - e, x1 + h, max(y1, y2) + e)
            if ly == "met3":
                b3 = 150 - HALF if sec == "NETS" else 0          # met3 wires are 300 wide
                r = (r[0] - b3, r[1] - b3, r[2] + b3, r[3] + b3)
            add(net, r, {"met1": grid, "met2": grid2, "met3": grid3}[ly])
            if net in fixnets:
                {"met1": lines, "met2": lines2, "met3": lines3}[ly][net].append((r, (x1, y1), (x2, y2)))
        elif ly == "met3":
            add(net, (x1 - 400, y1 - 250, x1 + 400, y1 + 250), grid3)      # M3M4 via or patch: generous
            continue
        elif v := re.search(r"\b((?:L1M1|M1M2|M2M3)_PR\w*)", rest):
            if v[1] in VIA1:
                a, b = VIA1[v[1]]
                add(net, (x1 - a, y1 - b, x1 + a, y1 + b))
            if v[1].startswith("M1M2") and net in fixnets:
                vias12[net].append((x1, y1))
            if v[1].startswith("M2M3") and net in fixnets:
                vias23[net].append((x1, y1))
            if v[1].startswith("M2M3"):
                add(net, (x1 - 185, y1 - 185, x1 + 185, y1 + 185), grid3)
            if not v[1].startswith("L1M1"):
                add(net, (x1 - 185, y1 - 185, x1 + 185, y1 + 185), grid2)     # largest met2 pad
            if v[1].startswith("L1M1") and net in fixnets:
                contacts[net].append((x1, y1))
        elif q := re.search(r"RECT \( (-?\d+) (-?\d+) (-?\d+) (-?\d+) \)", rest):
            if ly in ("met1", "met2"):
                g = grid if ly == "met1" else grid2
                add(net, (x1 + int(q[1]), y1 + int(q[2]), x1 + int(q[3]), y1 + int(q[4])), g)
        elif sec == "SPECIALNETS":     # power vias: met1 pad lies in the rail; keep a margin around it
            add(net, (x1 - 800, y1 - 240, x1 + 800, y1 + 240))
            add(net, (x1 - 800, y1 - 240, x1 + 800, y1 + 240), grid2)
rows = collections.defaultdict(dict)
fills = collections.defaultdict(dict)
for n, i in inst.items():
    if "__fill_" in i[0]:
        fills[i[2]][i[1]] = (n, i[1], i[1] + size[i[0]][0], i[3])
    for r in obs1.get(i[0], []):
        add("#" + n, place(r, i))
    for p, rs in pins.get(i[0], {}).items():
        for ly, r in rs:
            if ly == "met1":
                add({"VPWR": "VDD", "VGND": "VSS"}.get(p) or pinnet.get((n, p), "#" + n), place(r, i))


def clear(net, r, grid=grid, SP=SP, at=None):
    """no other net's shape within SP of r; shapes sit in every grid cell they reach (plus SP), so scan every cell r covers
    (a stub can be several um long: the cell at its centre alone misses metal near its ends).
    at = the stub's start point: then the net's own shapes count too (Magic checks spacing within a net: a notch; and a stub
    that meets its own net twice can close a hole); the stub may touch only the shapes that contain its start point"""
    for i in range(r[0] // G, r[2] // G + 1):
        for j in range(r[1] // G, r[3] // G + 1):
            for n, q in grid.get((i, j), []):
                if n == net and at is None:
                    continue
                dx, dy = max(q[0] - r[2], r[0] - q[2], 0), max(q[1] - r[3], r[1] - q[3], 0)
                if n == net and not (dx or dy) and q[0] <= at[0] <= q[2] and q[1] <= at[1] <= q[3]:
                    continue                    # the metal the stub starts on
                if dx * dx + dy * dy < SP * SP:
                    return False
    return True


def seg(a, b):
    return (min(a[0], b[0]) - HALF, min(a[1], b[1]) - HALF, max(a[0], b[0]) + HALF, max(a[1], b[1]) + HALF)


def flood(segs, rects, step):
    """centre-line points (every `step` nm) of the segments connected to any of rects, and the segments' rects"""
    hit = lambda a, b: a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]
    todo, seen, pts, got = list(rects), set(), set(), list(rects)
    while todo:
        q = todo.pop()
        for k, w in enumerate(segs):
            if k not in seen and hit(q, w[0]):
                seen.add(k)
                todo.append(w[0])
                got.append(w[0])
                (ax, ay), (bx, by) = w[1], w[2]
                n = max(abs(ax - bx), abs(ay - by)) // step + 1
                pts |= {(ax + (bx - ax) * i // n // 5 * 5, ay + (by - ay) * i // n // 5 * 5) for i in range(n + 1)}
    return pts, got


def island(net, src, reach=6000, step=100):
    """points on the met1 metal joined to the gate's contact, at most `reach` away"""
    pts, _ = flood(lines[net], [(src[0] - 145, src[1] - 115, src[0] + 145, src[1] + 115)], step)
    return [p for p in pts if abs(p[0] - src[0]) < reach and abs(p[1] - src[1]) < reach]


def node(net, seeds, level, step=460):
    """met1, met2 and met3 points of the gate's node as it exists when metal `level` is etched (metals above are not there yet);
    seeds: met1 rects at the gate"""
    p1, p2, p3, r1, r2, r3 = set(), set(), set(), list(seeds), [], []
    on = lambda v, rs: any(r[0] <= v[0] <= r[2] and r[1] <= v[1] <= r[3] for r in rs)
    pad = lambda vs: [(x - 130, y - 130, x + 130, y + 130) for x, y in vs]
    while True:
        n0 = len(r1) + len(r2) + len(r3)
        p1, r1 = flood(lines[net], r1, step)
        if level >= 2:
            p2, r2 = flood(lines2[net], r2 + pad(v for v in vias12[net] if on(v, r1) and not on(v, r2)), step)
            r1 += pad(v for v in vias12[net] if on(v, r2) and not on(v, r1))
        if level >= 3:
            p3, r3 = flood(lines3[net], r3 + pad(v for v in vias23[net] if on(v, r2) and not on(v, r3)), step)
            r2 += pad(v for v in vias23[net] if on(v, r3) and not on(v, r2))
        r1, r2, r3 = list(dict.fromkeys(r1)), list(dict.fromkeys(r2)), list(dict.fromkeys(r3))
        if len(r1) + len(r2) + len(r3) == n0:
            return p1, p2, p3


def notch(p, pad, pad0=None):
    """the path's own shapes come within SP of each other without touching: the end via pad against all segments but the
    last, a start via pad (pad0, when the stub adds one) against all segments but the first, and segments that do not
    share a point"""
    sg = [seg(a, b) for a, b in zip(p, p[1:])]
    pairs = [(pad, r) for r in sg[:-1]] + [(sg[i], sg[j]) for i in range(len(sg)) for j in range(i + 2, len(sg))]
    if pad0:
        pairs += [(pad0, r) for r in sg[1:]]
    for a, b in pairs:
        dx, dy = max(a[0] - b[2], b[0] - a[2], 0), max(a[1] - b[3], b[1] - a[3], 0)
        if (dx or dy) and dx * dx + dy * dy < SP * SP:
            return True
    return False


def route(net, src, dx, dy, met2=False, on_wire=False):
    """shortest clean path from src to a via position in the diode at (dx, dy); (points, length) or None
    met2: contact -> M1M2 -> met2 -> M1M2 -> diode contact (the met1 pads are 320 x 290 there); on_wire: src lies on a met2 wire"""
    x0, y0 = src
    best = None
    g = grid2 if met2 else grid
    px, py = (160, 130) if met2 else (145, 115)
    if met2 and not on_wire and not (clear(net, (x0 - 160, y0 - 130, x0 + 160, y0 + 130)) and
                     clear(net, (x0 - 130, y0 - 160, x0 + 130, y0 + 160), grid2)):
        return None
    vx = sorted(range(dx + 260, dx + 661, 40), key=lambda x: abs(x - x0))
    ys = sorted({y0} | set(range(dy + 420, dy + 2301, 20)), key=lambda y: abs(y - y0))
    for y in ys:
        if best and abs(y - y0) >= best[1]:
            break
        if not dy + 420 <= y <= dy + 2300:
            continue
        for x in vx:
            L = abs(x - x0) + abs(y - y0)
            if best and L >= best[1]:
                break
            if not clear(net, (x - px, y - py, x + px, y + py), at=src):
                continue
            if met2 and not clear(net, (x - 130, y - 160, x + 130, y + 160), grid2, at=src):
                continue
            mids = [x0] if y == y0 else [x0, x] + list(range(min(x0, x) + 100, max(x0, x), 100))
            for xm in mids:
                p = [(x0, y0), (xm, y0), (xm, y), (x, y)]
                p = [a for i, a in enumerate(p) if i == 0 or a != p[i - 1]]
                if all(clear(net, seg(a, b), g, at=src) for a, b in zip(p, p[1:])) and not notch(p, (x - 130, y - 160, x + 130, y + 160) if met2 else (x - px, y - py, x + px, y + py),
                                                                                   (x0 - 140, y0 - 185, x0 + 140, y0 + 185) if met2 else None):
                    best = (p, L)
                    break
    return best


def far(net, pts, met2, met3=False):
    """diode at any of the points of the gate's node: it protects the gate equally well there"""
    best = None
    for pt in sorted(pts):
        if met3 and not (clear(net, (pt[0] - 165, pt[1] - 165, pt[0] + 165, pt[1] + 165), grid3, 300) and
                         clear(net, (pt[0] - 140, pt[1] - 185, pt[0] + 140, pt[1] + 185), grid2)):
            continue                                                # M2M3_PR at pt
        row = (pt[1] - ROW0) // 2720 * 2720 + ROW0
        for y in [row + k * 2720 for k in sorted(range(-WIDE, WIDE + 1), key=abs)]:
            for n, a, b, o in list(fills[y].values()):
                if a > pt[0] + REACH - 2000 or b < pt[0] - REACH + 2000:
                    continue
                for d in range(a, b - 2 * SITE + 1, SITE):
                    lb = max(d + 260 - pt[0], pt[0] - d - 660, 0) + max(y + 420 - pt[1], pt[1] - y - 2300, 0)
                    if lb > REACH or (best and lb >= best[1]):
                        continue
                    z = route(net, pt, d, y, met2, met2)
                    if z and (best is None or z[1] < best[1]):
                        best = (z[0], z[1], d, n, a, b, o, met2, y)
    return best


import os
REACH, WIDE = int(os.environ.get("ANT_REACH", 5000)), int(os.environ.get("ANT_ROWS", 1))   # far(): stub length bound, rows each way
ROW0 = collections.Counter(i[2] % 2720 for i in inst.values()).most_common(1)[0][0]
MAXD = int(sys.argv[5]) if len(sys.argv) > 5 else 1
TAG = sys.argv[6] if len(sys.argv) > 6 else "ANTS_"
nfar, drop3 = 0, set()
out, fails, lens, nd, kinds = open(OUT, "w"), [], [], 0, collections.Counter()
for (iname, pname), (net, ratio, level, want) in sorted(need.items(), key=lambda k: -k[1][1]):
    i = inst[iname]
    un = unesc(net)
    rects = [place(r, i) for ly, r in pins[i[0]][pname] if ly == "li1"]
    src = [c for c in set(contacts[un]) if any(r[0] <= c[0] <= r[2] and r[1] <= c[1] <= r[3] for r in rects)]
    want = min(MAXD, want)
    x1, x2, y = i[1], i[1] + size[i[0]][0], i[2]
    seeds = [(x - 145, y_ - 115, x + 145, y_ + 115) for x, y_ in src] + \
        [place(r, i) for ly, r in pins[i[0]][pname] if ly == "met1"]      # dfrtp RESET_B: met1 of its own
    pts = None
    got = 0
    for _ in range(want):
        cand = []
        for n, a, b, o in list(fills[y].values()):
            if b < x1 - 6000 or a > x2 + 6000:
                continue
            for d in range(a, b - 2 * SITE + 1, SITE):
                dist = max(d - x2, x1 - d - 2 * SITE, 0)
                if dist <= 5000:
                    cand.append((dist, d, n, a, b, o))
        best = None
        for starts, m2 in ((lambda: src, False), (lambda: [q for c in src for q in island(un, c)], False),
                           (lambda: src, True)):
            if m2 and level == 1:          # a met2 hop does not protect the gate from its met1
                continue
            st = starts()
            for dist, d, n, a, b, o in sorted(cand):
                if best and dist >= best[1]:
                    break
                for c in st:
                    z = route(un, c, d, y, m2)
                    if z and (best is None or z[1] < best[1]):
                        best = (z[0], z[1], d, n, a, b, o, m2, y)
            if best:
                break
        if not best:
            pts = pts or node(un, seeds, level)
            best = far(un, pts[0], False) or far(un, pts[1], True)
            if not best and (best := far(un, pts[2], True, True)):
                drop3.add(best[0][0])
            nfar += best is not None
        if not best:
            break
        p, L, d, n, a, b, o, m2, yd = best
        kinds[m2] += 1
        name = f"{TAG}D{nd}"
        nd += 1
        got += 1
        lens.append(L)
        print("D", name, d, yd, net, o, sep="\t", file=out)
        if not n.startswith(TAG):
            print("X", n, sep="\t", file=out)
        print(("W4" if p[0] in drop3 else "W2" if p[0] in src else "W3") if m2 else "W", net, ";".join(f"{q[0]},{q[1]}" for q in p), f"{p[-1][0]},{p[-1][1]}", sep="\t", file=out)
        for s, e in zip(p, p[1:]):
            add(un, seg(s, e), grid2 if m2 else grid)
        if p[0] in drop3:
            add(un, (p[0][0] - 185, p[0][1] - 185, p[0][0] + 185, p[0][1] + 185), grid2)
        start_via = m2 and p[0] in src
        for q in (p[0], p[-1]) if start_via else (p[-1],):
            add(un, (q[0] - 160, q[1] - 130, q[0] + 160, q[1] + 130))
            if m2:
                add(un, (q[0] - 130, q[1] - 160, q[0] + 130, q[1] + 160), grid2)
        del fills[yd][a]
        for k, (s, e) in enumerate(((a, d), (d + 2 * SITE, b))):
            if e > s:
                fills[yd][s] = (f"{name}_F{k}", s, e, o)
    if got < want:
        fails.append((round(ratio), got, want, iname, pname, net, len(src)))
print(f"pins {len(need)}: {nd} diodes, {len(fails)} pins not fully served, {kinds[True]} met2 hops, {nfar} along the wire; stub length median "
      f"{sorted(lens)[len(lens) // 2] / 1000} um, max {max(lens) / 1000} um")
for f in fails:
    print("  short:", *f)
for y, row in fills.items():
    for n, a, b, o in row.values():
        if n.startswith(TAG):
            k = 0
            while a < b:
                w = next(w for w in (8, 4, 2, 1) if a + w * SITE <= b)
                print("F", f"{n}_{k}", a, y, f"sky130_fd_sc_hd__fill_{w}", o, sep="\t", file=out)
                a, k = a + w * SITE, k + 1
out.close()
