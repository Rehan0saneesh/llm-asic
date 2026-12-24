#!/usr/bin/env python3
"""
Build docs.pdf: MOS-NanoH product specification (Part I: spec sheet, performance, interfaces, dimensions,
certifications) and technical breakdown (Part II: every component with diagrams). Figures: docs/doc_figs.py.
  .venv/bin/python docs/make_docs_pdf.py            -> docs.pdf (repo root)
P&R numbers come from docs/pnr_results.json (written by rtl/chip/sky130/collect_results.py after a P&R run);
the floorplan picture from docs/fig/floorplan_cells.csv (same script).
"""
from __future__ import annotations

import csv
import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_LEFT  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.platypus import (CondPageBreak, Image, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate,  # noqa: E402
                                Spacer, Table, TableStyle)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIG = os.path.join(HERE, "fig")
os.makedirs(FIG, exist_ok=True)

# ---------------------------------------------------------------- fonts / styles
FD = os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf")
pdfmetrics.registerFont(TTFont("DV", os.path.join(FD, "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DV-B", os.path.join(FD, "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("DV-I", os.path.join(FD, "DejaVuSans-Oblique.ttf")))
pdfmetrics.registerFont(TTFont("DV-BI", os.path.join(FD, "DejaVuSans-BoldOblique.ttf")))
pdfmetrics.registerFont(TTFont("DVM", os.path.join(FD, "DejaVuSansMono.ttf")))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DV-B", italic="DV-I", boldItalic="DV-BI")

INK = colors.HexColor("#191919")
INK2 = colors.HexColor("#666666")
RULE = colors.HexColor("#d9d9d9")
HEAD_BG = colors.HexColor("#f2f2f2")
ACCENT = colors.HexColor("#1b64be")

S = {
    "title": ParagraphStyle("title", fontName="DV-B", fontSize=24, leading=30, textColor=INK, spaceAfter=6),
    "subtitle": ParagraphStyle("subtitle", fontName="DV", fontSize=12, leading=16, textColor=INK2, spaceAfter=18),
    "h1": ParagraphStyle("h1", fontName="DV-B", fontSize=16, leading=21, textColor=INK, spaceBefore=6, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="DV-B", fontSize=12, leading=16, textColor=INK, spaceBefore=10, spaceAfter=4),
    "h3": ParagraphStyle("h3", fontName="DV-B", fontSize=10, leading=14, textColor=INK, spaceBefore=6, spaceAfter=2),
    "body": ParagraphStyle("body", fontName="DV", fontSize=9.2, leading=13.2, textColor=INK, spaceAfter=5,
                           alignment=TA_LEFT),
    "bullet": ParagraphStyle("bullet", fontName="DV", fontSize=9.2, leading=13, textColor=INK, leftIndent=12,
                             bulletIndent=2, spaceAfter=2),
    "bullet2": ParagraphStyle("bullet2", fontName="DV", fontSize=9.0, leading=12.5, textColor=INK, leftIndent=24,
                              bulletIndent=14, spaceAfter=1),
    "cell": ParagraphStyle("cell", fontName="DV", fontSize=8, leading=10.4, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="DV-B", fontSize=8, leading=10.4, textColor=INK),
    "caption": ParagraphStyle("caption", fontName="DV-I", fontSize=8, leading=10.5, textColor=INK2, spaceAfter=10),
    "code": ParagraphStyle("code", fontName="DVM", fontSize=7.4, leading=9.6, textColor=INK, leftIndent=6,
                           backColor=colors.HexColor("#f7f7f7"), borderPadding=4, spaceBefore=3, spaceAfter=8),
    "callout": ParagraphStyle("callout", fontName="DV", fontSize=9.2, leading=13.2, textColor=INK, leftIndent=8,
                              borderColor=ACCENT, borderWidth=0, borderPadding=6,
                              backColor=colors.HexColor("#eef4fc"), spaceBefore=4, spaceAfter=10),
}

story: list = []


def P(t, st="body"):
    story.append(Paragraph(t, S[st]))


def B(items, st="bullet"):
    for t in items:
        story.append(Paragraph(t, S[st], bulletText="•" if st == "bullet" else "–"))


def H1(t, need=110):
    story.append(CondPageBreak(need * mm))
    story.append(Paragraph(t, S["h1"]))


def H2(t):
    story.append(Paragraph(t, S["h2"]))


def H3(t):
    story.append(Paragraph(t, S["h3"]))


def CODE(t):
    story.append(Preformatted(t, S["code"]))


def CALLOUT(t):
    story.append(Paragraph(t, S["callout"]))


def T(rows, widths, head=True, bold_first_col=False):
    data = []
    for i, r in enumerate(rows):
        row = []
        for j, c in enumerate(r):
            st = "cellb" if (head and i == 0) or (bold_first_col and j == 0) else "cell"
            row.append(Paragraph(str(c), S[st]))
        data.append(row)
    tw = 174 * mm
    t = Table(data, colWidths=[w * tw for w in widths], repeatRows=1 if head else 0, hAlign="LEFT")
    st = [("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
          ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    if head:
        st += [("BACKGROUND", (0, 0), (-1, 0), HEAD_BG), ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK2)]
    t.setStyle(TableStyle(st))
    story.append(t)
    story.append(Spacer(1, 8))


def SUBFIG(title, path, width_mm, caption):
    """H2 heading kept on the same page as its figure"""
    from reportlab.lib.utils import ImageReader
    iw, ih = ImageReader(path).getSize()
    w = width_mm * mm
    story.append(KeepTogether([Paragraph(title, S["h2"]), Image(path, width=w, height=w * ih / iw), Spacer(1, 3),
                               Paragraph(caption, S["caption"])]))


def FIGURE(path, width_mm, caption):
    from reportlab.lib.utils import ImageReader
    iw, ih = ImageReader(path).getSize()
    w = width_mm * mm
    story.append(KeepTogether([Image(path, width=w, height=w * ih / iw), Spacer(1, 3), Paragraph(caption, S["caption"])]))


# ---------------------------------------------------------------- data
R = json.load(open(os.path.join(HERE, "pnr_results.json")))
SR = R["sram"]
OLD = R["flop"]
H366 = R["h366k_sram"]
CLK_TOK = 74000          # the documented layout ps40_v2: SRAM VMEM 3-clock step, PIPE = 1, sampler; 64-token mean
                         # (sim_chip.py --sram --pipe --sampler)
CLK_TOK_P0 = 68984       # same without PIPE = 1 and sampler (the vm3_40 layout), mean over 64 tokens (sim_chip.py --sram)
CLK_TOK_2 = 45989        # s98k, SRAM VMEM, 2-clock step (VM_SRAM = 1, the first layout), mean over 64 tokens
CLK_TOK_FLOP = 22994     # s98k, flop VMEM, mean over 64 tokens
MHZ = SR["clock_mhz"]
PG = SR.get("power_gls")          # power with the activity of a gate-level simulation (collect_results.py ACT=...)
P_MW = PG["total_w"] * 1e3 if PG else SR["power_w"] * 1e3
P_HOW = "with the switching activity of a gate-level simulation" if PG else "estimate, 10% uniform activity"
TPS = MHZ * 1e6 / CLK_TOK
TPS_2 = 10e6 / CLK_TOK_2  # the first layout: 2-clock step at 10 MHz

# chart palette (dataviz reference palette, light mode, validated): slot 1 blue, slot 2 orange; ink colors
C_BLUE, C_ORANGE = "#257de0", "#f47230"
C_INK, C_INK2, C_GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": C_INK2,
                     "axes.labelcolor": C_INK2, "xtick.color": C_INK2, "ytick.color": C_INK2,
                     "axes.spines.top": False, "axes.spines.right": False})


def fig_area():
    """Stacked horizontal bars: standard cells vs SRAM macros for the three SKY130 builds."""
    fig, ax = plt.subplots(figsize=(6.6, 2.6), dpi=200)
    names = ["366k model, flop VMEM", "366k model, SRAM VMEM", "98k model, SRAM VMEM,\nbanked ROM (final)"]
    cells = [OLD["cell_area_mm2"], H366["cell_area_mm2"], SR["synth_cell_area_mm2"]]
    macros = [0.0, H366["macro_area_mm2"], SR["macro_area_mm2"]]
    y = [2, 1, 0]
    ax.barh(y, cells, height=0.5, color=C_BLUE, label="Standard cells (incl. VMEM flops)", edgecolor="white",
            linewidth=1.5)
    ax.barh(y, macros, left=cells, height=0.5, color=C_ORANGE, label="SRAM macros", edgecolor="white",
            linewidth=1.5)
    for yi, c, m in zip(y, cells, macros):
        ax.text(c + m + 0.06, yi, f"{c + m:.2f} mm²", va="center", color=C_INK, fontsize=8.5)
    ax.set_yticks(y, names)
    ax.set_xlim(0, 5.6)
    ax.set_xlabel("Area before placement buffering (mm²)")
    ax.xaxis.grid(True, color=C_GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False, fontsize=8)
    fig.tight_layout()
    p = os.path.join(FIG, "area.png")
    fig.savefig(p)
    plt.close(fig)
    return p


def fig_floorplan():
    """Placed design: SRAM macros + standard-cell density (sequential blue) from the final ODB."""
    xs, ys, ar = [], [], []
    with open(os.path.join(FIG, "floorplan_cells.csv")) as f:
        for r in csv.reader(f):
            xs.append(float(r[0])); ys.append(float(r[1])); ar.append(float(r[2]))
    macros = json.load(open(os.path.join(FIG, "floorplan_macros.json")))
    import numpy as np
    W, Hh = R["die_um"]
    bins = 40
    hist, xe, ye = np.histogram2d(xs, ys, bins=[int(W / bins), int(Hh / bins)], range=[[0, W], [0, Hh]], weights=ar)
    util = hist.T / (bins * bins)
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("blue", ["#ffffff", "#cce3fd", "#84b9f3", "#338ced", "#1b64be",
                                                      "#0e3d7e"])
    fig, ax = plt.subplots(figsize=(4.6, 5.4), dpi=200)
    im = ax.imshow(util, origin="lower", extent=[0, W, 0, Hh], cmap=cmap, vmin=0, vmax=1, interpolation="nearest")
    for m in macros:
        x0, y0, x1, y1 = m["bbox"]
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor="#f47230", edgecolor="white", linewidth=1.5))
        ax.text((x0 + x1) / 2, (y0 + y1) / 2, m["label"], ha="center", va="center", color="white", fontsize=7.5)
    ax.add_patch(Rectangle((0, 0), W, Hh, fill=False, edgecolor=C_INK2, linewidth=0.8))
    ax.set_xlim(-30, W + 30); ax.set_ylim(-30, Hh + 30)
    ax.set_aspect("equal")
    ax.set_xlabel("x (µm)"); ax.set_ylabel("y (µm)")
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cb.set_label("Std-cell area per 40 µm bin (fraction)", color=C_INK2)
    cb.outline.set_visible(False)
    fig.tight_layout()
    p = os.path.join(FIG, "floorplan.png")
    fig.savefig(p)
    plt.close(fig)
    return p


def fig_timing():
    """Three-clock unit step (VM_SRAM = 2): clk, gclk, SRAM read/write events."""
    fig, ax = plt.subplots(figsize=(6.8, 2.6), dpi=200)
    T = 1.0
    n = 4
    rows = {"clk": 2.0, "gclk": 1.0}
    for name, yb in rows.items():
        xs, ys = [], []
        for k in range(n):
            t = k * T
            v = [1, 0] if name == "clk" else [k % 3 == 0, 0]   # gclk: first half of the cycle that starts a step
            for (a, b), vv in zip([(t, t + T / 2), (t + T / 2, t + T)], v):
                xs += [a, b]; ys += [yb + 0.6 * vv, yb + 0.6 * vv]
        ax.plot(xs, ys, color=C_INK, linewidth=1.4)
        ax.text(-0.12, yb + 0.3, name, ha="right", va="center", color=C_INK, fontsize=9)
    for k in range(n):
        ax.text(k + 0.5, 2.85, "ABCA"[k], ha="center", color=C_INK2, fontsize=9, fontweight="bold")
        ax.axvline(k, color=C_GRID, linewidth=0.8, zorder=0)
    ax.axvline(n, color=C_GRID, linewidth=0.8, zorder=0)
    ev = [(1, -0.55, "SRAM latches\nread address", C_BLUE), (1.5, 0.1, "read data\nvalid", C_BLUE),
          (2, -0.55, "read data\nregistered", C_BLUE),
          (3, 0.1, "units update;\nSRAM latches write", C_ORANGE), (3.5, -0.55, "array\nwritten", C_ORANGE)]
    for x, ty, lab, c in ev:
        ax.annotate(lab, xy=(x, 0.97), xytext=(x, ty), ha="center", va="bottom", fontsize=7, color=C_INK,
                    bbox=dict(boxstyle="square,pad=0.15", fc="white", ec="none"),
                    arrowprops=dict(arrowstyle="->", color=c, linewidth=1.2))
    ax.annotate("", xy=(0, -0.95), xytext=(3, -0.95), arrowprops=dict(arrowstyle="<->", color=C_INK2, linewidth=0.8))
    ax.text(1.5, -1.25, "one unit step (3 clk cycles)", ha="center", color=C_INK2, fontsize=8)
    ax.set_xlim(-0.6, n + 0.05); ax.set_ylim(-1.4, 3.1)
    ax.axis("off")
    fig.tight_layout()
    p = os.path.join(FIG, "timing.png")
    fig.savefig(p)
    plt.close(fig)
    return p



# ---------------------------------------------------------------- data for the new figures
import pickle  # noqa: E402
import sys  # noqa: E402

sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import doc_figs as DF  # noqa: E402

# multi-corner STA of the documented layout ps40_v2 (rtl/chip/sky130/corners.tcl on 6_final with RCX parasitics; SRAM
# macro TT liberty in every corner), 40 ns. vm3_40 for comparison: SS -28.03 / TT +4.21 / FF +17.28 setup.
CORNER_STA = [
    dict(label="SS · 100 °C · 1.60 V", setup=-16.13, hold=0.40),
    dict(label="TT · 25 °C · 1.80 V", setup=10.97, hold=0.23),
    dict(label="FF · −40 °C · 1.95 V", setup=18.27, hold=0.17),
]
for c in CORNER_STA:
    c["fmax"] = 1000.0 / (40.0 - c["setup"])
# worst SS paths of the vm3_40 layout (PIPE = 0) by segment (path_nets.py on corners.log), ns after the launching
# register: the paths PIPE = 1 splits
PATHS = [("NORM output\n→ SRAM write",
          [("launch", 2.98), ("v·r × + shift", 28.76), ("× γ", 20.87), ("round", 6.89), ("sat", 3.58),
           ("→ din", 6.91)]),
         ("LROM → router\nscore",
          [("launch", 1.43), ("LUT addr", 10.06), ("LUT ROM", 14.66), ("interp ×", 10.11), ("round", 14.80),
           ("score add", 20.34)])]
IMG = None
try:
    import __main__
    from mos.chip.build_nemotron import LazyTensor  # noqa: F401  (images pickled by build_nemotron)
    __main__.LazyTensor = LazyTensor
    IMG = pickle.load(open(os.path.join(ROOT, "build", "nano", "image.pkl"), "rb"))
except Exception as e:  # noqa: BLE001
    print("note: no chip image for the VMEM map:", e)
VMAP = IMG.meta["vmap"] if IMG else None
MS_TOK_125 = CLK_TOK / 12.5e6 * 1e3
MS_TOK = CLK_TOK / (MHZ * 1e6) * 1e3


def MONO(t):
    return f"<font name='DVM'>{t}</font>"


def PART(title, sub):
    story.append(PageBreak())
    story.append(Spacer(1, 70 * mm))
    story.append(Paragraph(title, S["title"]))
    story.append(Paragraph(sub, S["subtitle"]))


def STATUS(t):
    story.append(Paragraph(t, S["status"]))


S["status"] = ParagraphStyle("status", fontName="DV-B", fontSize=8.6, leading=12, textColor=colors.HexColor("#7a4a00"),
                             backColor=colors.HexColor("#fff4dc"), borderPadding=6, spaceBefore=4, spaceAfter=12)
S["kicker"] = ParagraphStyle("kicker", fontName="DV-B", fontSize=9, leading=12, textColor=ACCENT, spaceAfter=2)


# ---------------------------------------------------------------- content
def build():
    sr = SR
    out = FIG
    f_area, f_fp, f_tim = fig_area(), fig_floorplan(), fig_timing()
    f_sys = DF.fig_system(out, 12.5e6 / CLK_TOK)
    f_perf = DF.fig_perf(out, CORNER_STA, CLK_TOK)
    f_pow = DF.fig_power(out, sr["power_by_activity_w"], MHZ, (P_MW, PG["mean_activity"]) if PG else None)
    f_die = DF.fig_die(out, R["die_um"], json.load(open(os.path.join(FIG, "floorplan_macros.json"))))
    f_pin = DF.fig_pinout(out)
    f_blk = DF.fig_block(out)
    f_mod = DF.fig_model(out)
    f_proto = DF.fig_protocol(out)
    f_paths = DF.fig_paths(out, PATHS, 40.0)
    f_vm = DF.fig_vmem(out, VMAP, IMG.vmem_words, IMG.r8) if IMG else None
    flows = {
        "matvec": DF.fig_flow(out, "matvec", [
            ("VMEM x", "int8 activations", "mem"), ("weight ROM", "INT4 q · 8 / clock\n48 banks", "rom"),
            ("8 MAC lanes", "Σ q·x per\n32-column group", "compute"), ("× k", "UINT8 group\nscale (ROM)", "rom"),
            ("accumulate", "one row", "compute"), ("requantize", "(acc·M) >> SH\nsaturate 8/16 b", "compute"),
            ("VMEM y", "or add into\nthe residual", "mem")], regs=(4,)),
        "norm": DF.fig_flow(out, "norm", [
            ("VMEM x", "group of n", "mem"), ("Σ x²", "48-bit sum", "compute"), ("rsqrt LUT", "256 × 16 b", "rom"),
            ("x · r", "round >> e+8", "compute"), ("× γ", "24-bit γ (CROM)", "rom"),
            ("round, sat", ">> SH, int8/16", "compute"), ("VMEM y", "", "mem")], regs=(1, 2), pipe=(3, 4),
            note="solid bar: existing register · dashed bar: register added by PIPE = 1 (without it, the worst layout "
                 "path ran from the VMEM read through x·r and ×γ to the write port)"),
        "argmax": DF.fig_flow(out, "argmax", [
            ("VMEM logits", "int16, 64", "mem"), ("LFSR", "16 bit, 8 steps\nper element", "compute"),
            ("Gumbel LUT", "−ln(−ln u)\n256 × int16", "rom"), ("× tq", "T · 16, >> f11", "compute"),
            ("+ logit", "32-bit score", "compute"), ("running max", "first max wins", "compute"),
            ("next token", "TOK_OUT", "io")], pipe=(3,),
            note="tq = 0: noise is 0 and the result is the plain argmax (greedy), bit-identical to the old unit"),
        "conv": DF.fig_flow(out, "conv", [
            ("VMEM x", "int16 channels", "mem"), ("history", "3 previous x\n(VMEM)", "mem"),
            ("4-tap MAC", "int8 taps (CROM)", "rom"), ("+ bias", "CROM", "rom"),
            ("requantize", "M, SH per\nchannel", "compute"), ("VMEM y", "history shifts\nby one", "mem")]),
        "ssm": DF.fig_flow(out, "ssm", [
            ("dt", "per head (VMEM)", "mem"), ("dt, exp(dt·A)", "2 LUTs / head", "rom"),
            ("x, B, C", "VMEM", "mem"), ("state update", "s ← s·dA + dt·x·B\nP × N per head", "compute"),
            ("state s", "int16 (VMEM)\n1,024 words", "mem"), ("y = C·s + D·x", "per-head scales", "compute"),
            ("VMEM y", "int16", "mem")]),
        "attn": DF.fig_flow(out, "attn", [
            ("q, k, v", "VMEM", "mem"), ("KV ring", "32 slots · slot =\npos mod 32", "mem"),
            ("pass 1", "s = q·K, max", "compute"), ("exp LUT", "p = exp(s − max)", "rom"),
            ("pass 2", "Σp · Σp·V", "compute"), ("1 / Σp", "reciprocal LUT", "rom"),
            ("VMEM o", "requantize", "mem")]),
        "router": DF.fig_flow(out, "router", [
            ("VMEM logits", "4 experts", "mem"), ("sigmoid LUT", "LROM", "rom"), ("+ bias", "correction (CROM)", "rom"),
            ("top-2", "first max wins", "compute"), ("normalise", "reciprocal LUT\n× routed scale", "compute"),
            ("weights, eidx", "VMEM + expert\nselect regs", "mem")], pipe=(1,)),
    }
    f_ver = DF.fig_verif(out, [
        ("Golden model (mos/chip/isa.py)", "integer specification; float reference vs Hugging Face 7.8e-7", True),
        ("RTL vs golden (Verilator)", "bit-exact: flop, SRAM, PIPE and sampler builds", True),
        ("Caravel core", "Wishbone at random phases + GPIO: 64/64 tokens", True),
        ("Firmware co-simulation", "host ⇄ RP2040 firmware ⇄ chip RTL: byte-identical", True),
        ("Gate-level, routed netlist", "SKY130 cell models + PDK SRAM model: token matches", True),
        ("Static timing, 3 corners", "SS / TT / FF with extracted parasitics", True),
        ("Physical checks", "Magic DRC 0, Netgen LVS match, 0 antenna nets (SRAMs as abstracts)", True),
        ("Foundry sign-off", "Caravel wrapper hardening, ChipFoundry precheck", False),
        ("Silicon", "fabrication, bring-up, measurement", False)])

    # ================================================================ cover
    story.append(Spacer(1, 30 * mm))
    P("MODEL-ON-SILICON LANGUAGE-MODEL ACCELERATOR", "kicker")
    P("MOS-NanoH", "title")
    P("A language model hardwired into a SKY130 chip, plugged into any computer over USB-C. "
      "Product specification and technical reference.", "subtitle")
    STATUS("PRELIMINARY · PRE-SILICON. Every figure in this document comes from simulation, static timing analysis "
           "or layout in this repository, or is marked as an estimate. No chip has been fabricated or measured, and "
           "no certification has been obtained.")
    FIGURE(f_sys, 172, "The MOS-NanoH USB-C module: the host sends characters as token ids over a USB serial port; "
           "an RP2040 microcontroller drives the chip, which returns the next character.")
    T([["Part I · Product specification", "Part II · Technical breakdown"],
       ["1 Overview and key features", "9 System architecture"],
       ["2 Specifications at a glance", "10 Host software and protocol"],
       ["3 Performance", "11 USB-C bridge firmware (RP2040)"],
       ["4 Electrical and operating conditions", "12 Caravel integration"],
       ["5 Interfaces and pinout", "13 The chip core: sequencer, ISA, VMEM, clocking"],
       ["6 Mechanical dimensions", "14 Compute units"],
       ["7 Certifications and compliance", "15 Hardwired ROMs and numerics"],
       ["8 Availability and limitations", "16 The model"],
       ["", "17 Physical implementation (SKY130)"],
       ["", "18 Verification"],
       ["", "19 Issues, risks and limits · 20 Roadmap · 21 Reproduction · A File map"]], [0.5, 0.5])

    # ================================================================ PART I
    PART("Part I · Product specification", f"MOS-NanoH on SKY130 (Caravel user project), layout {R['variant']}, "
         f"status {R['date']}")

    H1("1  Overview")
    P("MOS-NanoH is a <b>model-on-silicon</b> chip: the weights of a small language model are built into the chip's "
      "logic as read-only memory, and all of the model's working state (activations, recurrent state, attention "
      "cache) lives in on-chip SRAM. There is no external memory and no software model on the host: the host sends "
      "a character, the chip returns the most likely next character (or a sampled one) and keeps the whole history "
      "in its internal state.")
    P("The chip is built in SkyWater's open 130 nm process (SKY130) as a user project for ChipFoundry's Caravel "
      "shuttle. The USB-C module pairs it with an RP2040 microcontroller that appears to the host as a standard USB "
      "serial port, so it works without drivers on Linux, macOS and Windows.")
    H3("Key features")
    B([
        "<b>98k-parameter NemotronH-architecture model</b> in hardware: Mamba-2 state-space layers, mixture-of-experts "
        "(4 experts, top-2, plus a shared expert) and grouped-query attention, 64-character vocabulary.",
        f"<b>~{TPS:.0f} tokens/s at {MHZ:.0f} MHz</b> (typical silicon); {12.5e6 / CLK_TOK:.0f} tokens/s at the 12.5 MHz default, which "
        "meets timing in every analysed corner.",
        "<b>Unlimited sequence length</b>: recurrent Mamba state plus a 32-slot sliding-window KV cache; a sequence "
        "reset starts a new conversation.",
        "<b>On-chip sampling</b> (sampler builds): Gumbel-max sampling at temperature 0–3.75, deterministic for a "
        "given prompt and temperature; temperature 0 is exact greedy decoding.",
        "<b>No external memory</b>: 97,280 INT4 weights in 48 standard-cell ROM banks; 5 KB of working state in "
        "three 2 KB SRAM macros.",
        f"<b>~{P_MW:.0f} mW</b> at {MHZ:.0f} MHz, {P_HOW} (USB bus power is ample).",
        "<b>Three host interfaces</b>: USB-C through the RP2040 bridge; the chip's GPIO interface for any "
        "microcontroller; Wishbone registers for Caravel's built-in RISC-V core (UART firmware provided).",
        "<b>Open source end to end</b>: model training, compiler, RTL, layout scripts, firmware and host tool.",
    ])
    H3("Intended uses")
    B(["Demonstrating and teaching model-on-silicon inference: the whole model, cycle by cycle, is inspectable.",
       "A reference platform for the larger MOS chip families (same compiler, RTL and verification flow; §20).",
       "Not a general-purpose assistant: a 98k-parameter character model writes plausible text in the style of its "
       "training corpus (software documentation), nothing more."])

    H1("2  Specifications at a glance")
    T([["Parameter", "Value", "Basis"],
       ["Model", "MOS-NanoH s98k: 5 layers (Mamba-2, MoE, Mamba-2, attention, MoE), d_model 64, 64-symbol vocabulary",
        "experiments/nano"],
       ["Weights", "97,280 INT4 + UINT8 group scales, hardwired (48 ROM banks)", "compiled image"],
       ["Working memory", "3,786 words / 5,066 bytes in 3 × 2 KB SRAM (OpenRAM)", "compiled image"],
       ["Context", "unbounded (recurrent state) · attention window 32 tokens", "architecture"],
       ["Decoding", "greedy, or Gumbel-max sampling T = 0–3.75 in steps of 0.25 (sampler builds)", "RTL, verified"],
       ["Process", "SkyWater SKY130 (130 nm), sky130_fd_sc_hd standard cells, 5 metal layers", "layout"],
       ["Design size", f"{R['die_um'][0] / 1000:.2f} × {R['die_um'][1] / 1000:.2f} mm in the Caravel user area; "
                       f"{sr['n_cells']:,} cells, {sr['n_flops']:,} flip-flops, 3 SRAM macros", "layout"],
       ["Clock", f"12.5 MHz default (all corners) · {MHZ:.0f} MHz typical (TT) · f_max ≈ "
                 f"{CORNER_STA[0]['fmax']:.1f} / {CORNER_STA[1]['fmax']:.0f} / {CORNER_STA[2]['fmax']:.0f} MHz "
                 "SS / TT / FF", "STA, extracted"],
       ["Throughput", f"{CLK_TOK:,} clocks per token → {12.5e6 / CLK_TOK:.0f} tokens/s at 12.5 MHz, {TPS:.0f} at {MHZ:.0f} MHz",
        "RTL simulation"],
       ["Latency per token", f"{MS_TOK_125:.1f} ms at 12.5 MHz · {MS_TOK:.2f} ms at {MHZ:.0f} MHz", "RTL simulation"],
       ["Power", (f"{P_MW:.1f} mW at {MHZ:.0f} MHz ({P_HOW}); " if PG else "") +
                 f"{sr['power_by_activity_w']['0.1'] * 1e3:.0f} mW at {MHZ:.0f} MHz (10% activity; "
                 f"{sr['power_by_activity_w']['0.05'] * 1e3:.0f}–{sr['power_by_activity_w']['0.2'] * 1e3:.0f} mW "
                 "for 5–20%)", "estimate"],
       ["Host link", "USB-C, USB 1.1 full speed, CDC serial class (RP2040)", "firmware, co-simulated"],
       ["Chip interfaces", "GPIO (6-bit token in/out, start, reset, busy, done, 4-bit temperature) · Wishbone slave",
        "RTL, verified"],
       ["Model quality", "0.790 nats/char on held-out text; 77.4% next-character accuracy", "golden model"]],
      [0.2, 0.6, 0.2], bold_first_col=True)

    H1("3  Performance")
    H2("Decode rate")
    P("A token takes the same number of clocks every time (the program is fixed; only data changes), "
      f"<b>{CLK_TOK:,} clocks</b> on average over 64 tokens, so the rate is set by the clock. The chip is fully "
      "synchronous: any clock below f_max works. The bridge firmware's default of 12.5 MHz and the RP2040's "
      "125 MHz / 8 = 15.625 MHz both meet timing in the slow corner; 25 MHz is the typical-silicon operating point.")
    FIGURE(f_perf, 168, "Figure 1. Maximum decode rate per process corner (static timing on the routed layout with "
           "extracted wire parasitics; the SRAM macro's timing model exists for the typical corner only and is used "
           "in all three).")
    T([["Clock", "Tokens/s", "ms / token", "Meets timing in"],
       ["12.5 MHz (bridge default)", f"{12.5e6 / CLK_TOK:.0f}", f"{MS_TOK_125:.1f}", "SS, TT, FF"],
       ["15.625 MHz (125 MHz / 8)", f"{15.625e6 / CLK_TOK:.0f}", f"{CLK_TOK / 15.625e3:.2f}", "SS, TT, FF"],
       [f"{MHZ:.0f} MHz", f"{TPS:.0f}", f"{MS_TOK:.2f}", "TT, FF (not SS)"],
       [f"{CORNER_STA[2]['fmax']:.0f} MHz", f"{CORNER_STA[2]['fmax'] * 1e6 / CLK_TOK:.0f}",
        f"{CLK_TOK / CORNER_STA[2]['fmax'] / 1e3:.2f}", "FF only"]], [0.3, 0.2, 0.2, 0.3])
    P("<b>Host overhead.</b> The <font name='DVM'>G</font> command generates up to 255 tokens per request and "
      "streams each one as it is produced, so generation runs at the chip's rate. Prompt characters are fed one "
      "<font name='DVM'>F</font> command each, which adds one USB round trip (about 1 ms) per character.")
    H2("Power")
    FIGURE(f_pow, 168, "Figure 2. Power at the typical corner with extracted parasitics (OpenROAD). Orange: each net's "
           "own switching activity, counted in a gate-level simulation of one token (rtl/chip/sky130/vcd_activity.py, "
           "power_vcd.tcl); blue: the same layout with every net toggling at a uniform rate, for comparison. The SRAM "
           "macros' share comes from their analytical model in every bar." if PG else
           "Figure 2. Power estimate with uniform switching activity (OpenROAD, typical corner).")
    H2("Model quality")
    T([["Metric (held-out text, 2,048 characters)", "Chip (integer)", "Float weights"],
       ["Loss (nats per character)", "<b>0.790</b>", "0.747"],
       ["Next-character accuracy", "77.4%", "—"],
       ["Top-1 agreement with the float model", "88.7%", "—"]], [0.5, 0.25, 0.25])
    P("Samples from the chip's bit-exact golden model, prompt <i>\"the software is provided \"</i>:")
    T([["Decoding", "Continuation (90 characters)"],
       ["greedy (T = 0)", "<i>that the above copyright notice and this permitted to do software without restriction, "
                          "inc</i>"],
       ["sampled, T = 0.5", "<i>that the same work and construes not local such third code that the library with the "
                            "stack</i>"]], [0.2, 0.8])
    P("At T ≥ 1 a model this small produces mostly noise. The text follows the licence boilerplate that dominates "
      "its training corpus.")

    H1("4  Electrical characteristics and operating conditions")
    STATUS("Not characterised. The values below are the design's analysis conditions and the Caravel platform's "
           "supply rails, not measured limits. Absolute maximum ratings are those of the SKY130 process and the "
           "Caravel padframe (see the foundry and ChipFoundry documentation).")
    T([["Parameter", "Min", "Typ", "Max", "Notes"],
       ["Core supply vccd1", "1.60", "1.80", "1.95", "V · analysed range (SS 1.60 V … FF 1.95 V)"],
       ["I/O supply vddio", "", "3.3", "", "V · Caravel GPIO pads"],
       ["Module supply (USB VBUS)", "4.75", "5.0", "5.25", "V · USB 2.0 specification range"],
       ["Junction temperature (analysed)", "−40", "25", "100", "°C · FF at −40, SS at 100"],
       ["Clock frequency", "—", "12.5", f"{CORNER_STA[0]['fmax']:.1f}", "MHz, all corners"],
       ["Clock frequency, typical silicon", "—", f"{MHZ:.0f}", f"{CORNER_STA[1]['fmax']:.0f}", "MHz, TT corner"],
       ["Core power", "", f"{P_MW:.0f}", f"{sr['power_by_activity_w']['0.2'] * 1e3:.0f}",
        f"mW at {MHZ:.0f} MHz · typ. from gate-level activity, max. at 20% uniform activity" if PG else
        f"mW at {MHZ:.0f} MHz · estimate"],
       ["Token in → next token", "", f"{CLK_TOK:,}", "", "clock cycles (64-token mean)"],
       ["Sequence reset", "", "11,358", "", "clock cycles (clears 3,786 VMEM words, 3 clocks each)"]],
      [0.3, 0.09, 0.09, 0.09, 0.43], bold_first_col=True)
    H2("Static timing by corner (routed layout, 40 ns constraint)")
    T([["Corner", "Setup worst slack", "Hold worst slack", "f_max"]] +
      [[c["label"], f"{c['setup']:+.2f} ns", f"{c['hold']:+.2f} ns", f"{c['fmax']:.1f} MHz"] for c in CORNER_STA],
      [0.34, 0.22, 0.22, 0.22])

    H1("5  Interfaces and pinout")
    H2("Chip GPIO (Caravel mprj_io)")
    FIGURE(f_pin, 172, "Figure 3. GPIO assignment. GPIO mode is selected by io25 = 1; the RP2040 bridge drives "
           "it. All unused and input pins are pulled down by the pad defaults (rtl/chip/caravel/user_defines.v).")
    T([["Signal", "Pins", "Dir.", "Function"],
       ["TOK_IN[5:0]", "io8–13", "in", "token to feed (vocabulary index 0–63)"],
       ["START", "io14", "in", "rising edge: process TOK_IN (ignored while BUSY)"],
       ["SEQ_RESET", "io15", "in", "rising edge: clear all state, start a new sequence"],
       ["MODE", "io25", "in", "1 = GPIO interface, 0 = Wishbone (default, pulled down)"],
       ["TEMP[3:0]", "io26–29", "in", "sampling temperature tq / 4 (sampler builds; 0 = greedy)"],
       ["TOK_OUT[5:0]", "io16–21", "out", "next token of the last fed token"],
       ["BUSY", "io22", "out", "high from the clock after a command until it completes"],
       ["DONE", "io23", "out", "toggles once per completed token"],
       ["UART RX / TX", "io5 / io6", "", "Caravel management UART (alternative host link, firmware/caravel)"]],
      [0.17, 0.14, 0.08, 0.61])
    H2("Wishbone registers (base 0x3000_0000, Caravel management core)")
    T([["Offset", "Access", "Register"],
       ["0x00", "W", "TOK_IN: write feeds one token (ignored while busy)"],
       ["0x04", "W", "CTRL: bit 0 = sequence reset"],
       ["0x08", "R", "STATUS: {POS[15:0], 13'b0, gpio_mode, done_sticky, busy}; reading clears done_sticky"],
       ["0x0C", "R", "TOK_OUT: next token"],
       ["0x10", "RW", "TEMP: tq = T × 16, 0 = greedy (sampler builds; reads 0 otherwise)"]], [0.12, 0.12, 0.76])
    H2("USB protocol (host ⇄ module)")
    T([["Command", "Bytes", "Reply"],
       ["Identify", "'I'", "ASCII line, e.g. \"MOS-NanoH s98k proto 1 vocab 64 (rp2040 bridge)\""],
       ["Reset", "'R'", "'K' after the sequence reset completes"],
       ["Temperature", "'T', tq", "'K'; T = tq / 16 (multiples of 4 on the bridge)"],
       ["Feed", "'F', token", "the next token (1 byte)"],
       ["Generate", "'G', n, token", "n tokens, each fed back and streamed as produced"],
       ["other", "", "'?'"]], [0.18, 0.2, 0.62])

    H1("6  Mechanical dimensions", need=150)
    FIGURE(f_die, 105, "Figure 4. The user-project macro as laid out (µm grid from the routed layout): three SRAM "
           "macros on the left edge, standard cells on the rest.")
    T([["Item", "Dimension", "Basis"],
       ["User-project macro (this design)", f"{R['die_um'][0] / 1000:.2f} × {R['die_um'][1] / 1000:.2f} mm "
                                             f"({R['die_um'][0] * R['die_um'][1] / 1e6:.2f} mm²)", "layout"],
       ["Caravel user area", "2.92 × 3.52 mm", "Caravel specification"],
       ["SRAM macro (×3)", "683.1 × 416.5 µm each", "macro LEF"],
       ["Standard-cell area / utilisation", f"{sr['final_cell_area_mm2']:.2f} mm² · {sr['final_util_pct']:.0f}% of "
                                            "the core", "layout"],
       ["Metal stack used", "met1–met5 (macros block met1–met4)", "layout"],
       ["Caravel die and package", "set by the ChipFoundry shuttle (Caravel harness die; packaged parts per the "
                                   "shuttle's package option); not selected yet", "—"],
       ["USB-C module", "not yet laid out. Reference: Raspberry Pi Pico (51 × 21 mm) as the RP2040 bridge on a "
                        "carrier with the packaged chip, USB-C receptacle and two regulators", "plan"]],
      [0.3, 0.5, 0.2], bold_first_col=True)

    H1("7  Certifications and compliance")
    STATUS("No certification, compliance test or regulatory filing has been performed. The table lists what a "
           "product built from this design would need, and the current status of each.")
    T([["Standard / programme", "Applies to", "Status", "What is needed"],
       ["ChipFoundry precheck (DRC, LVS, XOR, consistency)", "chip GDS", "not run",
        "re-harden in LibreLane inside caravel_user_project and pass make precheck"],
       ["SKY130 DRC / LVS sign-off (Magic, Netgen, KLayout)", "chip GDS", "Magic + Netgen clean; KLayout not run",
        "Layouts ps40_v2 (documented here), ps40 and vm3_40: 0 Magic DRC errors and a Netgen LVS match (signoff.sh), with the 3 SRAM macros as "
        "abstracts, so their insides are not checked"],
       ["ESD (HBM / CDM)", "chip", "not characterised",
        "relies on the Caravel padframe's protection; test on packaged parts"],
       ["USB 2.0 compliance (USB-IF)", "module", "not tested",
        "compliance testing; own USB VID/PID (the firmware currently uses the Pico SDK default, Raspberry Pi's "
        "VID 0x2E8A, which is not for product use)"],
       ["USB Type-C (CC termination)", "module", "designed only", "5.1 kΩ Rd on CC1/CC2 in the board notes"],
       ["FCC Part 15 Subpart B (unintentional radiator)", "module", "not tested", "EMC test of the finished module"],
       ["CE: EMC Directive 2014/30/EU, RoHS 2011/65/EU", "module", "not tested",
        "EMC test, RoHS declarations from the package and board suppliers"],
       ["UKCA", "module", "not tested", "as CE"],
       ["RoHS / REACH material declarations", "chip package, board", "not obtained",
        "supplier declarations for the shuttle package and the PCB assembly"]],
      [0.3, 0.13, 0.17, 0.4])
    H2("Design verification in place of certification")
    T([["Evidence", "Result"],
       ["RTL against the bit-exact golden model", "bit-exact over 64 tokens (flop VMEM and SRAM VMEM)"],
       ["Chip core with its host interface", "64/64 tokens over Wishbone and GPIO"],
       ["Host tool ⇄ USB bridge firmware ⇄ chip RTL (co-simulation)", "byte-identical to the golden model"],
       ["Routed gate-level netlist (SKY130 cell models)", "tokens match the RTL: 3/3 on ps40 as laid out (antennas, hold and power pins fixed); vm3_40 4/4 before its last re-route"],
       ["Layout", f"{sr['route_summary']}; setup and hold met at {MHZ:.0f} MHz (TT) and at 12.5 MHz in all corners"]],
      [0.5, 0.5])

    H1("8  Availability and limitations")
    T([["Availability", "Design only. Fabrication needs a ChipFoundry Caravel shuttle slot (public reporting puts it "
                        "around $15k for ~100 chips) after the sign-off steps in §7."],
       ["Silicon status", "none fabricated; all numbers pre-silicon"],
       ["Sampling", "on-chip sampling is in the layout (ps40_v2) and verified in gate-level simulation at T = 1.5"],
       ["Physical sign-off", "Magic DRC 0, Netgen LVS match, 0 antenna violations, power pins: done on the core macro; "
                             "the Caravel wrapper and ChipFoundry's precheck are still to do"],
       ["SRAM timing", "the OpenRAM macro's timing is an analytical model (typical corner only)"],
       ["Model", "a 98k-parameter character model: a demonstrator, not an assistant"]], [0.22, 0.78], head=False,
      bold_first_col=True)
    P("Part II §19 lists every known issue with its consequence and remedy.")

    # ================================================================ PART II
    PART("Part II · Technical breakdown", "Every component, how it works and how it was verified")

    H1("9  System architecture")
    P("Four components carry a character from an application to the chip and back: the host tool, the USB bridge "
      "firmware, the chip's host interface (Caravel core) and the model core (mos_chip). Each layer was verified "
      "against the same bit-exact golden model, so a mismatch anywhere would have shown up as a different token.")
    FIGURE(f_blk, 172, "Figure 5. The chip: host interface, the mos_chip core with its sequencer, six compute units, "
           "hardwired ROMs, the clock gate and VMEM in SRAM.")
    T([["Component", "Implementation", "Role"],
       ["Host tool", "host/mos_host.py (Python)", "text ⇄ token ids, protocol client; golden-model backend"],
       ["USB bridge", "firmware/rp2040/mos_bridge.c (C, Pico SDK)", "USB CDC ⇄ chip GPIO, chip clock"],
       ["Alternative link", "firmware/caravel/mos_fw.c (C, RISC-V)", "the chip's own management core serves the "
                                                                     "protocol on its UART"],
       ["Chip host interface", "rtl/chip/caravel/mos_caravel_core.sv", "Wishbone registers, GPIO synchronisers"],
       ["Model core", "rtl/chip/mos_chip.sv + 6 units", "runs the model one token at a time"],
       ["Model ROMs", "generated by rtl/chip/gen_chip.py", "weights, constants, tables, microcode"]],
      [0.2, 0.38, 0.42])

    H1("10  Host software and protocol")
    P(f"{MONO('host/mos_host.py')} encodes text with the 64-symbol vocabulary ({MONO('experiments/nano/vocab.json')}), "
      "sends the prompt with <font name='DVM'>F</font> commands, then generates with <font name='DVM'>G</font> and "
      "decodes the stream. Backends: <font name='DVM'>serial</font> (the module, the Caravel UART firmware or the "
      f"simulated device) and <font name='DVM'>golden</font> (runs {MONO('mos/chip/isa.py')} on the chip image, no "
      f"hardware). {MONO('host/fake_device.py')} serves the protocol from the golden model on a pseudo-terminal.")
    FIGURE(f_proto, 168, "Figure 6. Protocol sequence: reset, temperature, prompt feed, generation. The host waits "
           "for each reply before the next command.")
    CODE(".venv/bin/python host/mos_host.py --port /dev/ttyACM0 --prompt \"the software is \" -n 200\n"
         ".venv/bin/python host/mos_host.py --port /dev/ttyACM0 -t 0.5 -i          # sampled, interactive\n"
         ".venv/bin/python host/mos_host.py --backend golden --prompt \"the \"        # no hardware")

    H1("11  USB-C bridge firmware (RP2040)")
    P(f"{MONO('firmware/rp2040/mos_bridge.c')} turns the RP2040 into a USB CDC device and drives the chip's GPIO "
      "interface. For each token it waits for BUSY low, puts the token on GP0–5, pulses START, and waits until BUSY "
      "is low and DONE has toggled, then reads TOK_OUT. Temperature is set on GP17–20. The chip clock comes from "
      "the RP2040's clock output on GP21 (125 MHz / 10 = 12.5 MHz by default, CHIP_CLOCK_DIV), or from a local "
      "oscillator. Built with the Pico SDK to a 46 KB UF2 image.")
    T([["RP2040", "Chip", "Signal"], ["GP0–5", "io8–13", "TOK_IN"], ["GP6", "io14", "START"],
       ["GP7", "io15", "SEQ_RESET"], ["GP8", "io25", "MODE (held high)"], ["GP9–14", "io16–21", "TOK_OUT"],
       ["GP15", "io22", "BUSY"], ["GP16", "io23", "DONE"], ["GP17–20", "io26–29", "TEMP"],
       ["GP21", "clock pad", "chip clock (optional)"]], [0.2, 0.2, 0.6])
    P(f"<b>Co-simulation.</b> {MONO('firmware/rp2040/cosim/')} compiles the unchanged firmware against a small "
      "Pico SDK shim whose GPIO calls drive the Verilator model of the chip core, with a pseudo-terminal as the USB "
      "port. The host tool talking to it produced byte-identical text to the golden model, greedy and at T = 1.5.")

    H1("12  Caravel integration")
    P(f"{MONO('mos_caravel_core.sv')} wraps mos_chip for the Caravel user area. GPIO inputs pass through two-flop "
      "synchronisers and START / SEQ_RESET act on rising edges, so the external clock domain does not matter. "
      "Commands are accepted only while the chip is idle. DONE is presented as a toggle on GPIO, so a slow "
      "microcontroller cannot miss a one-clock pulse, and as a sticky bit plus irq[0] on Wishbone. "
      f"{MONO('user_defines.v')} sets every pad's power-up mode, so GPIO mode works without management firmware. "
      f"{MONO('firmware/caravel/mos_fw.c')} (1.4 KB, RISC-V) serves the USB protocol on the management UART for "
      "boards without the RP2040.")

    H1("13  The chip core: sequencer, instruction set, VMEM, clocking")
    P("mos_chip is a microcoded vector machine. A sequencer steps through a microcode ROM of 61 instructions (one "
      "pass per token); each instruction has 16 32-bit fields and is executed by exactly one unit, which reads and "
      "writes the single working memory VMEM. END increments the position and raises done with the next token.")
    T([["Op", "Unit", "Purpose"],
       ["MATVEC", "matvec", "y = requant(Σ_g k_g Σ_j q·x); flags: accumulate into residual, int16 output, MoE "
                            "expert indirection"],
       ["EMBED", "matvec", "copy one embedding row into the int16 residual"],
       ["NORM", "vec", "(grouped) RMSNorm: rsqrt table, per-channel γ"],
       ["LUT", "vec", "SiLU, relu², …: int8-indexed or int16-interpolated table"],
       ["EWMUL", "vec", "elementwise or scalar multiply + requantize"],
       ["CONV", "conv", "Mamba-2 depthwise causal conv1d (k = 4)"],
       ["SSM", "ssm", "Mamba-2 state update and output"],
       ["ATTN", "attn", "K/V write, two-pass softmax, P·V over a 32-slot window"],
       ["ROUTER", "router", "sigmoid + bias, top-2 experts, normalised weights"],
       ["ARGMAX", "vec", "next token: argmax, or Gumbel-max sampling"],
       ["END", "sequencer", "position++, done"]], [0.12, 0.12, 0.76])
    H2("VMEM")
    P("VMEM holds every piece of state. Words below R8 are 16-bit, the rest 8-bit; they are byte-packed into three "
      "512 × 32-bit OpenRAM macros (read port for reads, read/write port for writes, byte write mask). The sequence "
      "reset writes zeros to every word.")
    if f_vm:
        FIGURE(f_vm, 168, "Figure 7. VMEM allocation of the compiled MOS-NanoH image.")
    H2("Clocking: a three-clock unit step")
    P("The SRAM returns read data one clock edge after the address is latched, and OpenRAM drives it after the "
      "falling edge. Instead of adding read latency to six units, the units run on a gated clock that ticks once "
      "every three clocks (VM_SRAM = 2): cycle A latches the read address, cycle B registers the read data, cycle C "
      "computes and writes. The unit RTL is unchanged and stays bit-exact; logic fed by memory gets a full clock.")
    FIGURE(f_tim, 160, "Figure 8. One unit step. The array is written at the falling edge of the next A, before the "
           "next read, so no forwarding is needed.")

    H1("14  Compute units")
    P("Every unit reads VMEM once per step and is a direct implementation of its golden-model function in "
      f"{MONO('mos/chip/isa.py')}; the figures show the datapath of each. Colours: blue compute, orange memory, "
      "aqua hardwired ROM.")
    SUBFIG("14.1  matvec: matrix-vector products and embedding", flows["matvec"], 172, "Figure 9. matvec. Eight MAC lanes read eight INT4 weights per step from the "
           "weight ROM; each 32-column group is scaled by its UINT8 multiplier k, and each row is requantized by a "
           "hardwired (M, SH) pair. MoE layers select the expert's tensor through an indirection on the tensor id.")
    SUBFIG("14.2  vec: RMSNorm, tables, elementwise multiply, argmax and sampling", flows["norm"], 172, "Figure 10. NORM. Σx² over the group, rsqrt from a 256-entry table, x·r, then "
           "per-channel γ and a final rounding shift.")
    FIGURE(flows["argmax"], 172, "Figure 11. ARGMAX with the sampler: each logit gets tq × Gumbel noise from a "
           "table indexed by the LFSR's top byte; the largest score wins. The LFSR restarts at every sequence reset.")
    P("LUT applies a 256-entry table (int8 input) or a 257-knot interpolated table (int16 input); EWMUL is an "
      "elementwise or scalar multiply with requantization (also the per-layer residual rescale).")
    SUBFIG("14.3  conv: causal depthwise convolution", flows["conv"], 172, "Figure 12. conv (Mamba-2's k = 4 conv1d). The three previous inputs per channel "
           "are kept in VMEM and shifted after each token.")
    SUBFIG("14.4  ssm: Mamba-2 state space", flows["ssm"], 172, "Figure 13. ssm. Per head, dt and exp(dt·A) come from two tables indexed by the "
           "int8 dt; the P × N state is updated in place in VMEM, then y = C·s + D·x with per-head scales.")
    SUBFIG("14.5  attn: attention over a 32-token window", flows["attn"], 172, "Figure 14. attn. The new K/V go into ring slot pos mod 32; pass 1 finds the maximum "
           "score, pass 2 accumulates exp-table probabilities and P·V; a reciprocal table normalises.")
    SUBFIG("14.6  router: mixture-of-experts selection", flows["router"], 172, "Figure 15. router. Sigmoid scores plus a correction bias pick the top-2 of 4 "
           "experts; the chosen experts' ids steer the next matvecs.")

    H1("15  Hardwired ROMs and numerics")
    P(f"Everything model-specific is ROM generated by {MONO('rtl/chip/gen_chip.py')} from the compiled image: the "
      "weights (INT4), group multipliers, requantization constants, lookup tables, per-channel constants, tensor "
      "descriptors and the microcode. On SKY130 the ROMs are synthesized into standard-cell logic (there is no ROM "
      "compiler); the weight ROM is split into 48 banks of 256 words, each synthesized separately, which is what "
      "made routing close (§17).")
    T([["Tensor", "Format", "Why"],
       ["Weights", "INT4 q × UINT8 multiplier per 32 (chip) / 64 (Nemotron) columns × per-row scale",
        "one scale per row cost +56% perplexity on Nemotron; groups cost +4.6%"],
       ["Activations", "static-scale fixed point, int8 (MOS-NanoH) or int16 (Nemotron)",
        "every requant factor becomes a compile-time constant"],
       ["Requant", "sat((acc·M + 2^(SH−1)) >> SH), M 16-bit, SH 6-bit, per row", "no stored scales"],
       ["Nonlinearities", "256-entry tables (int8) or 257-knot interpolated tables (int16)", "exact for int8 inputs"],
       ["RMSNorm γ", "per-channel constants in the norm unit", "folding tiny γ into the next matrix lost accuracy"]],
      [0.15, 0.45, 0.4])
    P("ROM-style matvecs (shared MAC lanes streaming a hardwired ROM) were measured against constant-multiplier "
      "matvecs with Yosys: 21–25 transistors per weight versus 534 for a 64 × 64 matrix, so the ROM style is used "
      "for every matrix.")

    H1("16  The model")
    FIGURE(f_mod, 172, "Figure 16. MOS-NanoH s98k: the NemotronH layer pattern (Mamba-2, MoE, Mamba-2, attention, "
           "MoE) at d_model 64.")
    P("Trained on CPU on 30 MB of local documentation text with a 32-token attention window that matches the chip, "
      "then fine-tuned with quantization-aware training that runs the chip's exact INT4 quantizer.")
    T([["Model", "Float", "Chip", "Next-char acc.", "Top-1 agree"],
       ["s98k, float training", "0.652", "0.973", "71.7%", "80.7%"],
       ["<b>s98k + QAT (tapeout)</b>", "0.747", "<b>0.790</b>", "77.4%", "88.7%"],
       ["h366k (archived, did not route)", "0.570", "0.624", "81.4%", "93.3%"]], [0.34, 0.13, 0.13, 0.2, 0.2])
    P("<b>Long sequences.</b> The chip's loss rises with position (0.59 at characters 32–128, 0.78 at 128–512, 0.85 "
      "at 512–1,024). Continuing QAT on 512-character segments (55 min) lowered loss at 32–128 (0.59 → 0.57) and on "
      "the standard evaluation (0.790 → 0.770) but raised it past 128 characters (0.85 → 0.88 at 512–1,024), so it "
      "was not swapped in. Pinning the first KV slots (attention sinks) made it worse in every case (0.810 → 0.859 for 0 → 8 "
      f"sinks, {MONO('experiments/nano/kv_sinks.py')}), so the chip keeps a plain sliding window.")

    H1("17  Physical implementation (SKY130)")
    P("Flow: Yosys + ABC synthesis to sky130_fd_sc_hd, then OpenROAD-flow-scripts (ORFS 19326a2, OpenROAD "
      f"2.0-12381): floorplan, placement, clock tree, global and detailed routing, GDS ({MONO('run_pnr_full.sh')}).")
    FIGURE(f_fp, 100, "Figure 17. Placement: SRAM macros (orange) and standard-cell density (blue).")
    FIGURE(f_area, 160, "Figure 18. Area after synthesis for the three builds: SRAM instead of flip-flop VMEM "
           "removed 2.9 mm²; the 98k model halved the cells again.")
    H2("How the design was made to route")
    B(["<b>VMEM in SRAM.</b> The first build kept VMEM in 77,680 flip-flops (52% of the area) and failed global "
       "routing with ~214k overflowing cells.",
       "<b>Smaller model.</b> With SRAM the 366k-weight ROM still overflowed ~200k cells: the router's real "
       "capacity is ~45 m of wire. The model was cut to 98k weights.",
       "<b>Banked ROM.</b> Synthesized as one module the ROM became one dense cluster (50,637 overflowing cells); "
       "48 banks of 256 words route with zero overflow.",
       "<b>Cell padding.</b> Three empty sites beside every cell and stronger met1/met2 derating let detailed "
       "routing converge: 228,734 → 21,660 → 1,003 → 100 → 6 → 0 violations."])
    H2("Results (current layout)")
    T([["Stage", "Result"]] + [[k, v] for k, v in sr["table"]], [0.22, 0.78])
    H2("Timing: the critical paths")
    FIGURE(f_paths, 168, "Figure 19. The two worst setup paths in the slow corner, by segment (names recovered "
           "from the flat netlist with rtl/chip/sky130/path_nets.py). Both are long single-step datapaths: the NORM "
           "output with two multipliers in series, and a table read feeding the router's interpolation. Traced on the "
           "vm3_40 layout (PIPE = 0).")
    P("The RTL option <font name='DVM'>PIPE = 1</font> splits both paths: NORM in three steps, registered table "
      "output in the router and the vec LUT, a registered sampler score, and no interpolation logic when the model "
      "does not use it. It is bit-exact in every configuration and costs "
      f"{(CLK_TOK / CLK_TOK_P0 - 1) * 100:.1f}% more clocks per token together with the sampler. Measured on the "
      "layouts: slow-corner f_max 14.7 MHz (vm3_40) → "
      f"{CORNER_STA[0]['fmax']:.1f} MHz (ps40_v2), typical {CORNER_STA[1]['fmax']:.1f} MHz. ps40_v2's worst slow-corner "
      "path is now the SSM state update (SRAM read data → new state → accumulator).")

    H1("18  Verification")
    FIGURE(f_ver, 168, "Figure 20. Verification ladder: each level was checked against the bit-exact golden model.")
    T([["Check", "Result"],
       ["RTL vs golden, flop VMEM, 64 tokens", f"bit-exact (VMEM after every instruction, checksums, tokens); "
                                               f"{CLK_TOK_FLOP:,} clocks/token"],
       ["RTL vs golden, SRAM VMEM 3-clock step, 64 tokens", f"bit-exact; {CLK_TOK:,} clocks/token"],
       ["Sampler (T = 1, 1.25, 1.5) in flop, SRAM and PIPE builds", "bit-exact"],
       ["PIPE = 1 (flop, SRAM, act16 interpolation image)", "bit-exact"],
       ["Caravel core, Wishbone at random phases + GPIO", "64/64 tokens; with temperature: 16/16"],
       ["Host ⇄ RP2040 firmware ⇄ chip RTL", "byte-identical to golden (greedy 90 tokens, T = 1.5)"],
       ["Routed gate-level netlist (iverilog, SKY130 cell models, PDK SRAM model)", "3/3 tokens (final ps40, T = 1.5); vm3_40 4/4 before its last re-route"],
       ["Nemotron 3 Nano RTL vs golden, real weights, 2 tokens × 92 M cycles", "bit-exact"]], [0.55, 0.45])

    H1("19  Issues, risks and limits")
    P("Severity: <b>High</b> = can stop a working chip or invalidate a claim; <b>Medium</b> = needs work before "
      "tapeout or limits the result; <b>Low</b> = known limitation.")
    rows = [["#", "Severity", "Issue", "Consequence / what to do"]]
    for i, (sev, a, b) in enumerate(ISSUES, 1):
        rows.append([str(i), sev, a, b])
    T(rows, [0.04, 0.1, 0.38, 0.48])

    H1("20  Roadmap")
    H2("To fabrication on SKY130")
    B(["Re-harden mos_caravel_core and the wrapper in LibreLane inside ChipFoundry's caravel_user_project, with "
       "this layout's die, macro placement and constraints, the sampler and PIPE = 1.",
       "ps40 already has 0 antennas, hold margin and power pins (signoff.sh passes); after re-hardening, repeat signoff.sh and run make precheck.",
       "Submit to a shuttle; build the USB-C module; bring up and measure."])
    H2("Larger chips from the same design")
    P("The compiler, RTL and verification flow are process-independent. The same RTL configured for Nemotron 3 "
      "Nano 30B-A3B is bit-exact against its golden model with the real weights (31.6 B-weight ROM image, 1,029 "
      "instructions per token). A product-class chip would replicate the engines per layer and use mask-ROM and "
      "SRAM macros of an advanced process (needs a foundry partner and an NDA PDK). Two families are planned: "
      "MOS-1M (full 1M-token context on chip, multi-die) and MOS-C (one die with a Compaction Engine).")

    H1("21  Reproduction")
    CODE(".venv/bin/python experiments/nano/train_nano.py --init experiments/nano/s98k_fp --qat --minutes 20\n"
         ".venv/bin/python -m mos.chip.build_nano                           # -> build/nano/image.pkl\n"
         ".venv/bin/python rtl/chip/sim_chip.py build/nano/image.pkl --sram  # bit-exact check\n"
         "    # options: --sampler --temp 16 (sampling), --pipe (PIPE = 1)\n"
         "rtl/chip/caravel/run_tb_caravel.sh                                 # Wishbone / GPIO test\n"
         "source ~/eda/orfs-env.sh && rtl/chip/sky130/synth.sh   # synthesis\n"
         "rtl/chip/sky130/run_pnr_full.sh                        # floorplan .. GDS\n"
         "rtl/chip/sky130/gls/run_gls.sh <6_final.v> <dir> 1 0               # gate-level simulation\n"
         "ODB=.. SDC=.. SPEF=.. openroad -no_init -exit rtl/chip/sky130/corners.tcl\n"
         ".venv/bin/python rtl/chip/sky130/collect_results.py   # -> docs/pnr_results.json\n"
         ".venv/bin/python docs/make_docs_pdf.py                 # -> docs.pdf")

    H1("A  File map")
    T([["Path", "What"]] + FILES, [0.4, 0.6])

    doc = SimpleDocTemplate(os.path.join(ROOT, "docs.pdf"), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=16 * mm, title="MOS-NanoH: product specification and "
                            "technical reference", author="llm-asic project")

    def footer(canv, d):
        canv.saveState()
        canv.setFont("DV", 7.5)
        canv.setFillColor(INK2)
        canv.drawString(18 * mm, 9 * mm, "MOS-NanoH · product specification and technical reference · PRELIMINARY")
        canv.drawRightString(A4[0] - 18 * mm, 9 * mm, f"{d.page}")
        canv.restoreState()

    doc.build(story, onFirstPage=lambda c, d: None, onLaterPages=footer)


ISSUES = [
    ("High", "OpenRAM macro timing is <b>analytical</b> (generator estimate, not SPICE), typical corner only",
     "STA involving the SRAM is not sign-off quality; clock conservatively (12.5 MHz default)"),
    ("High", "ChipFoundry precheck not run. Magic DRC and LVS are clean only with the SRAM macros as abstracts (an "
             "OpenRAM macro alone gives 5.6 M errors in the full Magic deck, whose bit-cell exceptions it does not know)",
     "Run make precheck on the LibreLane-hardened wrapper; KLayout deck and density checks"),
    ("Low", "Fast-corner hold margin is +0.17 ns (after 9 in-place delay-cell swaps)",
     "Enough for STA; re-check with the wrapper's clock latency after hardening"),
    ("Medium", "The macro's power pins are VDD / VSS (met4/met5 straps), not Caravel's names",
     "The wrapper must connect VDD/VSS to vccd1/vssd1 (PDN_MACRO_CONNECTIONS)"),
    ("High", "No silicon evidence for the OpenRAM macro across process, voltage and temperature",
     "Check ChipFoundry's recommendation; VMEM is behind one module (mos_vmem_sram), so the macro can be swapped"),
    ("Low", "Antennas were repaired after detailed routing with 779 added diodes and short stubs, outside the usual "
            "flow (ant_stub.py; OpenROAD's own repair re-routes and creates new violations)",
     "check_antennas 0, DRC 0, LVS match; precheck will re-check them. A LibreLane re-harden may do it in-flow"),
    ("Medium", f"Slow corner (SS 100 °C 1.60 V) fails {MHZ:.0f} MHz (f_max ≈ {CORNER_STA[0]['fmax']:.1f} MHz)",
     f"Bridge default 12.5 MHz; 15.625 MHz (125 MHz / 8) also meets every corner: {15.625e6 / CLK_TOK:.0f} tok/s"),
    ("Medium", "Power comes from one token of gate-level simulation; the SRAM macros' share is from their analytical model",
     "Measure on silicon; longer simulations for other prompts and temperatures"),
    ("Medium", "The Caravel user_project_wrapper has not been hardened; the macro is the core only",
     "LibreLane wrapper hardening with vccd1/vssd1"),
    ("Medium", "Hardwired weights as standard-cell logic: wiring limits the model to ~98k weights in the Caravel area",
     "Larger models need a bigger die or a mask-ROM macro"),
    ("Medium", "Model quality: chip loss 0.790 nats/char (366k model: 0.624); loss rises past 128 characters",
     "512-char QAT tried: mixed (0.770 short, worse past 128 chars); next: longer runs, state regularisation"),
    ("Medium", "141 pins over max slew and 10 over max capacitance on extracted wires (1,209 / 51 before the "
               "post_route_eco.tcl rounds)", "Another ECO round, or buffering the long ROM nets earlier in the flow"),
    ("Low", "VMEM is undefined at power-up", "Firmware issues a sequence reset first (all firmware does)"),
    ("Low", "GPIO tokens are 6 bits", "Enough for the 64-symbol vocabulary; Wishbone carries 32 bits"),
    ("Low", "USB VID/PID is the Pico SDK default (Raspberry Pi)", "A product needs its own VID/PID"),
    ("Low", "The Nemotron image needs ~16 GB of mask ROM and 50.5 MB of VMEM",
     "A real Nemotron chip is a multi-die, funded project; the repository delivers its RTL and image"),
]

FILES = [
    ["ARCH.md, CONTINUE.md", "chip families, microarchitecture and compaction research; project log and task list"],
    ["host/", "host tool, protocol, simulated device"],
    ["firmware/rp2040/, firmware/caravel/", "USB bridge firmware (+ cosim/); Caravel management firmware"],
    ["mos/chip/isa.py", "the chip specification: bit-exact golden executor (incl. sampler)"],
    ["mos/chip/compile_chip.py, build_nano.py", "model → chip image compiler; MOS-NanoH image build"],
    ["experiments/nano/", "corpus, training (QAT), tapeout weights, kv_sinks.py"],
    ["rtl/chip/mos_*.sv", "the RTL: top, units, helpers"],
    ["rtl/chip/gen_chip.py, sim_chip.py", "ROM generator; bit-exact Verilator check"],
    ["rtl/chip/caravel/", "Caravel core, wrapper, pad defaults, testbench"],
    ["rtl/chip/sky130/", "synthesis, P&amp;R, ECO, STA corners, power, path_nets.py, gls/, orfs_patches/"],
    ["docs/make_docs_pdf.py, doc_figs.py → docs.pdf", "this document"],
]

if __name__ == "__main__":
    build()
    print("wrote", os.path.join(ROOT, "docs.pdf"))
