#!/usr/bin/env python3
"""Mode-aware STA of a synthesized netlist: one wire-free STA run per opcode (synth_sta.tcl with MODE = op, i.e.
set_case_analysis on the microcode opcode u_chip.op), keeping only the endpoints that can actually capture while
that instruction runs (the active unit's registers plus shared logic: VMEM, sequencer). Plain STA reports false
paths between units that never run together (e.g. vec's vm_rdata-driven LUT address through the shared LUT ROM
into the SSM's table registers, which only load in SSM states), so its worst slack hides the real limiter.

  python sta_modes.py NETLIST [--repair] [--jobs 5] [--keep DIR]
Prints, per opcode, the worst real endpoint group (slack at CLK_PERIOD_NS, default 40) and the needed period.
"period" = CLK_PERIOD_NS - slack is exact for one-period paths (VMEM read register, launched at the start of step
cycle C, to anything: the usual limiter); for the half-period SRAM dout -> rdata path (shown as
u_chip.g_vm.u_vm.rdata) the real need is 2 x (half period - slack), and gclk -> gclk paths have three periods.
"""
import argparse
import collections
import concurrent.futures as cf
import os
import re
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = {1: ("MATVEC", "u_mv"), 2: ("EMBED", "u_mv"), 3: ("NORM", "u_vec"), 4: ("LUT", "u_vec"), 5: ("EWMUL", "u_vec"),
       6: ("CONV", "u_conv"), 7: ("SSM", "u_ssm"), 8: ("ATTN", "u_attn"), 9: ("ROUTER", "u_rt"), 10: ("ARGMAX", "u_vec")}
UNITS = {u for _, u in OPS.values()}


def q_nets(netlist):
    """flop instance -> its Q net name (RTL register names survive on many flop outputs)."""
    txt = open(netlist).read()
    q = {}
    for m in re.finditer(r"sky130_fd_sc_hd__\w+\s+(\S+)\s*\((.*?)\);", txt, re.S):
        o = re.search(r"\.Q\(([^)]*)\)", m.group(2))
        if o:
            q[m.group(1)] = o.group(1).strip().lstrip("\\").strip()
    return q


def groups(report, q):
    """worst slack per (clock group, register name without bit index), from the -format end report."""
    grp, best = None, collections.OrderedDict()
    for line in open(report):
        if "max_delay/setup group" in line:
            grp = line.split()[-1]
            continue
        m = re.match(r"(\S+?)(?:/\S+)? \(\S+\)\s+\S+\s+\S+\s+(-?[\d.]+) \((?:VIOLATED|MET)\)", line)
        if not m or grp not in ("clk", "gclk"):
            continue
        name = re.sub(r"\[\d+\]", "", q.get(m.group(1), m.group(1)))
        best.setdefault((grp, name), float(m.group(2)))
    return best


def run(netlist, op, repair, out):
    env = dict(os.environ, NETLIST=netlist, MODE=str(op), NWORST="3000", REPAIR="1" if repair else "0")
    with open(out, "w") as f:
        subprocess.run(["openroad", "-no_init", "-exit", os.path.join(HERE, "synth_sta.tcl")], env=env, stdout=f,
                       stderr=subprocess.STDOUT, check=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("netlist")
    ap.add_argument("--repair", action="store_true", help="repair_design (fanout buffering) first; use for a "
                    "synthesized netlist, whose unbuffered ROM select nets otherwise dominate")
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--keep", default=None, help="directory for the per-op STA logs")
    a = ap.parse_args()
    d = a.keep or tempfile.mkdtemp(prefix="sta_modes_")
    os.makedirs(d, exist_ok=True)
    per = float(os.environ.get("CLK_PERIOD_NS", 40))
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        logs = dict(zip(OPS, ex.map(lambda op: run(a.netlist, op, a.repair, os.path.join(d, f"op{op}.log")), OPS)))
    q = q_nets(a.netlist)
    worst = None
    print(f"{'op':>3} {'name':7} {'slack':>7} {'period':>7}  worst real endpoint group   (next)")
    for op, (nm, unit) in OPS.items():
        keep = []
        for (g, n), s in groups(logs[op], q).items():
            u = [x for x in UNITS if f"u_chip.{x}." in n]
            if not u or u[0] == unit:
                keep.append((s, g, n))
        keep.sort()
        if not keep:
            print(f"{op:>3} {nm:7}  (no endpoints)")
            continue
        s, g, n = keep[0]
        nxt = "; ".join(f"{k[0]:.2f} {k[2]}" for k in keep[1:3])
        print(f"{op:>3} {nm:7} {s:7.2f} {per - s:7.2f}  {g} {n}   ({nxt})")
        if worst is None or s < worst[0]:
            worst = (s, nm, n)
    s, nm, n = worst
    print(f"limit: {nm} {n}: period {per - s:.2f} ns -> f_max {1000 / (per - s):.1f} MHz  (logs: {d})")


if __name__ == "__main__":
    main()
