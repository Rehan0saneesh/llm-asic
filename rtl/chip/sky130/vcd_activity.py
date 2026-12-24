#!/usr/bin/env python3
"""Per-net switching activity from a gate-level VCD (rtl/chip/sky130/gls/run_gls.sh GLS_ARGS=+VCD).
OpenSTA's read_power_activities matches VCD variables to pins, but the GLS dumps the flat netlist's NETS, so almost
nothing matched (only the ports). This counts each 1-bit net's transitions and high time instead; power_vcd.tcl then
puts them on the nets' driver pins with set_power_activity.
  python vcd_activity.py tokens.vcd out.tsv [tb clock period in ps, default 10000] [scope, default dut]
out.tsv: net <tab> transitions per tb clock cycle <tab> duty (fraction of time at 1); first line '# cycles <n>'."""
import sys
vcd, out = sys.argv[1], sys.argv[2]
period = int(sys.argv[3]) if len(sys.argv) > 3 else 10000
want = sys.argv[4] if len(sys.argv) > 4 else "dut"
names, scope = {}, []
f = open(vcd, "rb")
for l in f:
    t = l.split()
    if not t:
        continue
    if t[0] == b"$scope":
        scope.append(t[2])
    elif t[0] == b"$upscope":
        scope.pop()
    elif t[0] == b"$var" and scope and scope[-1] == want.encode() and t[2] == b"1":
        names.setdefault(t[3], []).append(t[4].decode())
    elif t[0] == b"$enddefinitions":
        break
val, last, high, tog = {}, {}, dict.fromkeys(names, 0), dict.fromkeys(names, 0)
now = 0
for l in f:
    c = l[:1]
    if c == b"#":
        now = int(l[1:])
    elif c in b"01xzXZ" and len(l) > 1:
        code = l[1:].rstrip()
        if code not in tog:
            continue
        v = c
        p = val.get(code)
        if p == b"1":
            high[code] += now - last[code]
        if p in (b"0", b"1") and v in (b"0", b"1") and v != p:
            tog[code] += 1
        val[code], last[code] = v, now
for code, p in val.items():
    if p == b"1":
        high[code] += now - last[code]
cycles = now / period
with open(out, "w") as o:
    print(f"# cycles {cycles:.0f} time_ps {now}", file=o)
    for code, ns in names.items():
        for n in ns:
            print(n, f"{tog[code] / cycles:.6g}", f"{high[code] / now:.4f}" if now else "0", sep="\t", file=o)
print(f"{len(names)} nets, {cycles:.0f} cycles, {sum(1 for c in tog if tog[c])} nets toggle")
