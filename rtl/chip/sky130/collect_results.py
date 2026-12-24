#!/usr/bin/env python3
"""
After run_pnr_full.sh: collect the ORFS results of the MOS-NanoH SKY130 build.
  - copies the GDS/DEF/netlist/SDC/reports into rtl/chip/sky130/out/pnr/
  - dumps cell positions + macro boxes for the floorplan figure (docs/fig/)
  - writes docs/pnr_results.json (used by docs/make_docs_pdf.py)
  .venv/bin/python rtl/chip/sky130/collect_results.py
"""
from __future__ import annotations

import datetime
import glob
import json
import os
import re
import shutil
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
FLOW = os.path.expanduser("~/eda/orfs-2024/flow")
SUB = "sky130hd/mos_nanoh/" + os.environ.get("FLOW_VARIANT", "base")
RES, REP, LOG = (os.path.join(FLOW, d, SUB) for d in ("results", "reports", "logs"))
OUT = os.path.join(HERE, "out", "pnr")
VARIANT = os.environ.get("FLOW_VARIANT", "base")
POST_ROUTE = {    # what was done after detailed routing, per layout (results in CONTINUE.md)
    "vm3_40": "post_route_eco.tcl, 2 rounds on the extracted (RCX) violators: 291 buffers on 275 nets, 27 resizes, "
              "775 antenna diodes; full re-route to 0 DRC violations",
    "ps40": "post_route_eco.tcl rounds on the extracted (RCX) slew/cap and hold violators, full re-route to 0 DRC "
            "violations; then without re-routing: 779 antenna diodes in filler places with spacing-checked stubs "
            "(ant_stub.py, ant_check.py), 9 hold delay cells swapped in place, VDD/VSS pins (finish_eco.tcl)",
}
FIG = os.path.join(ROOT, "docs", "fig")


def rd(p):
    return open(p).read() if os.path.exists(p) else ""


def metric(txt, key):
    """Value after a 'report_<key>' or '<key>' line in an ORFS report."""
    m = re.findall(rf"^{key}\s+(-?[\d.eE+-]+)", txt, re.M)
    return float(m[-1]) if m else None


def section(txt, title):
    m = re.search(rf"{re.escape(title)}\n-+\n(.*?)(?:\n=====|\Z)", txt, re.S)
    return m.group(1) if m else ""


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(FIG, exist_ok=True)
    for f in ["6_final.gds", "6_final.def", "6_final.v", "6_final.sdc", "6_final.spef", "1_synth.sdc"]:
        if os.path.exists(os.path.join(RES, f)):
            shutil.copy(os.path.join(RES, f), OUT)
    for f in glob.glob(os.path.join(REP, "*")):
        if os.path.isfile(f) and os.path.getsize(f) < 20e6:
            shutil.copy(f, OUT)
    for f in glob.glob(os.path.join(LOG, "*.log")):
        shutil.copy(f, OUT)

    fin = rd(os.path.join(REP, "6_finish.rpt"))
    cts = rd(os.path.join(REP, "4_cts_final.rpt"))
    grt = rd(os.path.join(LOG, "5_1_grt.log"))
    rte = rd(os.path.join(LOG, "5_3_route.log"))
    drc_rpt = rd(os.path.join(REP, "5_route_drc.rpt"))

    # timing per clock / worst slack
    ws = metric(fin, "worst slack")
    tns = metric(fin, "tns")
    wns = metric(fin, "wns")
    # hold: report_checks -path_delay min first slack
    hold = re.search(r"report_checks -path_delay min\n-+\n.*?(-?[\d.]+)\s+slack", fin, re.S)
    hold = float(hold.group(1)) if hold else None
    # power: explicit uniform activity on the final layout (power.tcl); the flow's default-activity number is not used
    power = {}
    fodb, fsdc = os.path.join(RES, "6_final.odb"), os.path.join(RES, "6_final.sdc")
    if os.path.exists(fodb):
        env = dict(os.environ, ODB=fodb, SDC=fsdc, SPEF=os.path.join(RES, "6_final.spef"))
        env.setdefault("FLOW_HOME", FLOW)
        r = subprocess.run([os.path.expanduser("~/eda/mamba/envs/openroad/bin/openroad"), "-no_init", "-exit",
                            os.path.join(HERE, "power.tcl")], capture_output=True, text=True, env=env)
        for a, t in re.findall(r"^POWER ([\d.]+) ([\d.eE+-]+)", r.stdout, re.M):
            power[float(a)] = float(t)
    power_w = power.get(0.1)
    area = (re.search(r"Design area (\d+) u\^2 (\d+)% utilization", fin)       # report_design_area is in the log
            or re.search(r"Design area (\d+) u\^2 (\d+)% utilization", rd(os.path.join(LOG, "6_report.log"))))
    # violations
    slew = metric(fin, "max slew violation count")
    cap = metric(fin, "max cap violation count")
    fo = metric(fin, "max fanout violation count")
    drc_n = len(re.findall(r"violation type", drc_rpt)) if drc_rpt else 0
    m = re.findall(r"Number of violations = (\d+)", rte)
    route_viol = int(m[-1]) if m else None
    wl = re.findall(r"Total wire length = ([\d.]+) um", rte)
    wl = float(wl[-1]) if wl else None
    gro = re.findall(r"Total\s+\d+\s+\d+\s+[\d.]+%\s+(\d+)\s*/\s*(\d+)\s*/\s*(\d+)", grt)
    grt_ovf = int(gro[-1][0]) if gro else None
    cts_buf = re.findall(r"Created (\d+) clock buffers", rd(os.path.join(LOG, "4_1_cts.log")))
    cts_sinks = re.findall(r'Clock net "([^"]+)" has (\d+) sinks', rd(os.path.join(LOG, "4_1_cts.log")))
    buf_ins = re.findall(r"Inserted (\d+) buffers in (\d+) nets", rd(os.path.join(LOG, "3_4_place_resized.log")))
    synth = rd(os.path.join(HERE, "out", "synth_stat.txt"))         # out/ holds the synthesis of the documented layout
    sa = re.search(r"Chip area for module '\\mos_caravel_core': ([\d.]+)", synth)
    ncells = re.search(r"Number of cells:\s+(\d+)", synth)
    nflops = sum(int(n) for n in re.findall(r"sky130_fd_sc_hd__(?:df|edf|sdf)\w*\s+(\d+)", synth))
    gwl = re.findall(r"Total wirelength: (\d+) um", grt)
    gds = os.path.join(RES, "6_final.gds")
    done = os.path.exists(gds)

    # clock period: from the flow's own SDC (constraint.sdc takes it from $CLK_PERIOD_NS)
    sdc = rd(os.path.join(RES, "6_final.sdc")) or rd(os.path.join(RES, "4_cts.sdc"))
    per = float(re.search(r"create_clock .*?-period ([\d.]+)", sdc).group(1))

    # floorplan dump
    tcl = os.path.join(FIG, "dump.tcl")
    odb = os.path.join(RES, "6_final.odb") if done else sorted(glob.glob(os.path.join(RES, "*.odb")),
                                                               key=os.path.getmtime)[-1]
    with open(tcl, "w") as f:
        f.write(f"""read_db {odb}
set b [ord::get_db_block]
set dbu [$b getDbUnitsPerMicron]
set fc [open {FIG}/floorplan_cells.csv w]
set fm [open {FIG}/floorplan_macros.txt w]
foreach i [$b getInsts] {{
  set m [$i getMaster]
  set bb [$i getBBox]
  set x0 [expr {{[$bb xMin]/double($dbu)}}]; set y0 [expr {{[$bb yMin]/double($dbu)}}]
  set x1 [expr {{[$bb xMax]/double($dbu)}}]; set y1 [expr {{[$bb yMax]/double($dbu)}}]
  if {{[$m isBlock]}} {{ puts $fm "[$i getName] $x0 $y0 $x1 $y1" }} elseif {{![string match *tapvpwr* [$m getName]] && ![string match *fill* [$m getName]] && ![string match *decap* [$m getName]]}} {{
    puts $fc "[expr {{($x0+$x1)/2}}],[expr {{($y0+$y1)/2}}],[expr {{($x1-$x0)*($y1-$y0)}}]"
  }}
}}
close $fc; close $fm
set die [$b getDieArea]
puts "DIE [expr {{[$die xMax]/double($dbu)}}] [expr {{[$die yMax]/double($dbu)}}]"
""")
    env = os.environ.copy()
    r = subprocess.run([os.path.expanduser("~/eda/mamba/envs/openroad/bin/openroad"), "-no_init", "-exit", tcl],
                       capture_output=True, text=True, env=env)
    die = [float(x) for x in re.search(r"DIE ([\d.]+) ([\d.]+)", r.stdout).groups()]
    macros = []
    for k, l in enumerate(sorted(open(os.path.join(FIG, "floorplan_macros.txt")).read().split("\n"))):
        if l.strip():
            p = l.split()
            macros.append({"name": p[0], "bbox": [float(v) for v in p[1:5]]})
    macros.sort(key=lambda m: m["bbox"][1])
    for k, m in enumerate(macros):
        m["label"] = f"SRAM {k}"
    json.dump(macros, open(os.path.join(FIG, "floorplan_macros.json"), "w"), indent=1)
    nmac = len(macros)
    mac_area = sum((m["bbox"][2] - m["bbox"][0]) * (m["bbox"][3] - m["bbox"][1]) for m in macros) / 1e6

    clock_mhz = 1000.0 / per
    timing = (f"setup worst slack {ws:+.2f} ns, TNS {tns:.2f}" if ws is not None else "n/a")
    if hold is not None:
        timing += f"; hold worst slack {hold:+.2f} ns"
    rows = [
        ["Synthesis", f"{float(sa.group(1)) / 1e6:.2f} mm² standard cells, {int(ncells.group(1)):,} cells "
                      f"(+ {nmac} SRAM macros, {mac_area:.2f} mm²); {nflops:,} flip-flops"],
    ]
    if buf_ins:
        rows.append(["Placement", f"resizer inserted {int(buf_ins[-1][0]):,} buffers in {int(buf_ins[-1][1]):,} nets, "
                                  "then an incremental re-spread (respread.tcl) before detailed placement"])
    if cts_sinks:
        sk = " + ".join(f"{int(n):,} ({c.split('.')[-1]})" for c, n in cts_sinks)
        rows.append(["Clock tree", f"{sk} sinks, {sum(int(x) for x in cts_buf):,} clock buffers "
                                   "(clk to the macros and the clock gate, gclk to the units)"])
    if grt_ovf is not None:
        rows.append(["Global routing", f"{grt_ovf} overflow" + (f"; {int(gwl[-1]) / 1e6:.1f} m of wire" if gwl else "")])
    if route_viol is not None:
        rows.append(["Detailed routing", f"{route_viol} DRC violations after the final iteration; total wire "
                                         f"{wl / 1e6:.1f} m" if wl else f"{route_viol} violations"])
    if os.path.exists(os.path.join(RES, "5_3_route.pre_eco.odb")):   # post_route_eco.tcl result swapped in
        rows.append(["Post-route repair", POST_ROUTE.get(VARIANT, "post_route_eco.tcl on the extracted (RCX) violators; "
                                                                  "full re-route to 0 DRC violations")])
    if area:
        rows.append(["Final area", f"{int(area.group(1)) / 1e6:.2f} mm² placed (cells + macros), "
                                   f"{area.group(2)}% of the core"])
    rows.append([f"Timing (TT, {clock_mhz:.0f} MHz)", timing])
    rows.append(["Electrical", f"max slew / cap / fanout violations: {slew:.0f} / {cap:.0f} / {fo:.0f}"
                 if slew is not None else "n/a"])
    # check_antennas on the routed wires: antenna_dr.tcl (6_antenna_dr.rpt) or, after ant_stub.tcl / finish_eco.tcl, the
    # newest 8_*_antenna.log (an empty report = clean)
    ants = [f for f in glob.glob(os.path.join(REP, "8_*_antenna.log")) + [os.path.join(REP, "6_antenna_dr.rpt")]
            if os.path.exists(f)]
    ant_dr = rd(max(ants, key=os.path.getmtime)) if ants else ""
    ant_clean = bool(ants) and not ant_dr.strip()
    ant_gr = rd(os.path.join(REP, "antenna.log"))           # ORFS check on the global routes only
    if ant_dr:
        n = len(set(re.findall(r"Net: (\S+)", ant_dr)))
        p = len(re.findall(r"Pin: ", ant_dr))
        rows.append(["Antenna (routed wires)", f"{n} nets / {p} gate pins over the ratio limit" if n else "clean"])
    elif ant_clean:
        rows.append(["Antenna (routed wires)", "clean (check_antennas: 0 nets)"])
    elif ant_gr:
        n = len(set(re.findall(r"Net: (\S+)", ant_gr)))
        rows.append(["Antenna (global-route estimate only)", f"{n} nets" if n else "clean"])
    psum = (f"~{power[0.1] * 1e3:.0f} mW at {clock_mhz:.0f} MHz with every net toggling in 10% of cycles "
            f"({power[0.05] * 1e3:.0f}–{power[0.2] * 1e3:.0f} mW for 5–20%); TT corner, extracted parasitics, "
            "SRAM power from the analytical model" if power else "n/a")
    # activity from a gate-level simulation (vcd_activity.py -> ACT=act.tsv): the measured number
    pact = None
    if os.environ.get("ACT") and os.path.exists(fodb):
        env = dict(os.environ, ODB=fodb, SDC=fsdc, SPEF=os.path.join(RES, "6_final.spef"))
        env.setdefault("FLOW_HOME", FLOW)
        r = subprocess.run([os.path.expanduser("~/eda/mamba/envs/openroad/bin/openroad"), "-no_init", "-exit",
                            os.path.join(HERE, "power_vcd.tcl")], capture_output=True, text=True, env=env)
        m = re.search(r"^POWER_VCD ([\d.eE+-]+) ([\d.eE+-]+) ([\d.eE+-]+) ([\d.eE+-]+)", r.stdout, re.M)
        g = dict(re.findall(r"^(Sequential|Combinational|Clock|Macro)\s+\S+\s+\S+\s+\S+\s+([\d.eE+-]+)", r.stdout, re.M))
        if m:
            pact = {"total_w": float(m[1]), "internal_w": float(m[2]), "switching_w": float(m[3]),
                    "leakage_w": float(m[4]), "by_group_w": {k: float(v) for k, v in g.items()}}
            acts = [float(l.split("\t")[1]) for l in open(os.environ["ACT"]) if not l.startswith("#")]
            pact["mean_activity"] = sum(acts) / len(acts)
            pact["source"] = os.environ.get("ACT_NOTE", "gate-level simulation")
            psum = (f"~{pact['total_w'] * 1e3:.1f} mW at {clock_mhz:.0f} MHz with the switching activity of a gate-level "
                    f"simulation (1 token; SRAM macros {pact['by_group_w'].get('Macro', 0) * 1e3:.1f} mW from their "
                    f"analytical model); uniform 10% activity would give ~{power[0.1] * 1e3:.0f} mW; TT corner, "
                    "extracted parasitics")
    if power:
        rows.append(["Power" if pact else "Power (estimate)", psum])
    rows.append(["GDS", "rtl/chip/sky130/out/pnr/6_final.gds" if done else "not produced"])

    res = {
        "date": datetime.date.today().isoformat(),
        "die_um": die,
        "flop": {"cell_area_mm2": 4.51},                       # h366k, flop VMEM (2026-12-07 run)
        "h366k_sram": {"cell_area_mm2": 1.58, "macro_area_mm2": 5 * 683.1 * 416.54 / 1e6},
        "variant": os.environ.get("FLOW_VARIANT", "base"),
        "sram": {
            "status_short": ("completes through GDS" + ("" if ant_clean else " (antenna repair still open)")) if done
                            else "is in progress",
            "synth_cell_area_mm2": float(sa.group(1)) / 1e6,
            "macro_area_mm2": mac_area, "n_macros": nmac, "n_cells": int(ncells.group(1)), "n_flops": nflops,
            "final_cell_area_mm2": (int(area.group(1)) / 1e6 - mac_area) if area else float("nan"),
            "final_util_pct": float(area.group(2)) if area else float("nan"),
            "clock_mhz": clock_mhz,
            "timing_summary": timing,
            "power_summary": psum, "power_by_activity_w": {str(k): v for k, v in power.items()},
            "power_gls": pact,
            "route_summary": (f"routes: {route_viol} DRC violations after detailed routing" if route_viol is not None
                              else "see §7.3"),
            "worst_slack_ns": ws, "tns": tns, "wns": wns, "hold_slack_ns": hold, "power_w": power_w,
            "drc_violations": route_viol, "wirelength_um": wl, "gds": done,
            "table": rows,
        },
    }
    json.dump(res, open(os.path.join(ROOT, "docs", "pnr_results.json"), "w"), indent=1)
    print(json.dumps(res["sram"], indent=1))


if __name__ == "__main__":
    main()
