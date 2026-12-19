#!/usr/bin/env python3
"""
Build docs.pdf: the full write-up of the MoS LLM ASIC project (concept, architecture, RTL, models, verification,
SKY130 physical design, capabilities, issues, reproduction).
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
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate,  # noqa: E402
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


def H1(t):
    story.append(PageBreak())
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
CLK_TOK = 68984          # s98k, SRAM VMEM, 3-clock step (VM_SRAM = 2), mean over 64 tokens (sim_chip.py --sram)
CLK_TOK_2 = 45989        # s98k, SRAM VMEM, 2-clock step (VM_SRAM = 1, the first layout), mean over 64 tokens
CLK_TOK_FLOP = 22994     # s98k, flop VMEM, mean over 64 tokens
MHZ = SR["clock_mhz"]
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


def fig_block():
    """Block diagram of mos_chip + Caravel core."""
    fig, ax = plt.subplots(figsize=(6.8, 3.6), dpi=200)
    ax.axis("off"); ax.set_xlim(0, 100); ax.set_ylim(0, 56)

    def box(x, y, w, h, t, fc="#ffffff", ec=C_INK2, fs=7.5, bold=False):
        ax.add_patch(Rectangle((x, y), w, h, facecolor=fc, edgecolor=ec, linewidth=1.0))
        ax.text(x + w / 2, y + h / 2, t, ha="center", va="center", fontsize=fs, color=C_INK,
                fontweight="bold" if bold else "normal")

    def arrow(x0, y0, x1, y1):
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle="->", color=C_INK2, lw=1))

    box(1, 1, 98, 54, "", fc="#fafafa")
    ax.text(3, 52.5, "mos_caravel_core (Caravel user project)", fontsize=8, color=C_INK2, va="center")
    box(3, 30, 16, 18, "Wishbone regs\n+ GPIO mode\n(host interface)")
    box(23, 3, 74, 46, "", fc="#ffffff")
    ax.text(25, 46.5, "mos_chip", fontsize=8, color=C_INK2, va="center", fontweight="bold")
    box(25, 33, 16, 10, "sequencer\n+ microcode\nROM (mos_prog)")
    units = ["matvec", "vec", "conv", "ssm", "attn", "router"]
    for i, u in enumerate(units):
        box(45 + i * 8.6, 33, 8, 10, u)
    box(45, 18, 51, 11, "hardwired ROMs (standard-cell logic)\nweights INT4 in 48 banks · group multipliers k · "
        "requant M/SH\ntables · constants · tensor descriptors", fc="#eef4fc", fs=7)
    box(25, 5, 13.5, 24, "clock gate\nmos_icg\n(units step on\nevery 2nd clk)", fc="#ffffff", fs=7)
    box(45, 5, 51, 10, "VMEM: 3 OpenRAM SRAM macros\n(sky130_sram_2kbyte_1rw1r_32x512_8, 6 KB)", fc="#fde3d6", fs=7)
    arrow(19, 39, 25, 39)
    arrow(41, 38, 45, 38)
    for i in range(6):
        arrow(49 + i * 8.6, 33, 49 + i * 8.6, 29)
    ax.plot([45, 43, 43], [35, 35, 10], color=C_INK2, lw=1)   # units <-> VMEM bus, routed left of the ROM box
    arrow(43, 10, 45, 10)
    ax.text(41.2, 22, "VMEM read/write", fontsize=6.3, color=C_INK2, ha="center", va="center", rotation=90)
    fig.tight_layout()
    p = os.path.join(FIG, "block.png")
    fig.savefig(p)
    plt.close(fig)
    return p


# ---------------------------------------------------------------- content
def build():
    f_area, f_fp, f_tim, f_blk = fig_area(), fig_floorplan(), fig_timing(), fig_block()
    sr = SR

    # ---- title
    story.append(Spacer(1, 40 * mm))
    P("MoS LLM ASIC", "title")
    P("Model-on-silicon language-model chips: technical write-up of the design, verification, SKY130 physical "
      "implementation, capabilities and open issues", "subtitle")
    P(f"Status as of {R['date']}. Repository: <font name='DVM'>llm-asic</font>. All numbers in this document come "
      "from runs in the repository (scripts named next to each result) unless marked as an estimate.")
    story.append(Spacer(1, 10))
    T([["Section", "Contents"],
       ["1  Summary", "What exists, what works, what the chip can do, the main open issues"],
       ["2  Concept", "Model-on-silicon, the two chip families, performance model"],
       ["3  Numerics and weight storage", "Integer formats, ROM vs constant-multiplier matvecs"],
       ["4  The full-chip RTL", "Microcoded vector machine, instruction set, units, VMEM, clocking"],
       ["5  Models", "MOS-NanoH (SKY130) and Nemotron 3 Nano 30B-A3B (2 nm hand-off)"],
       ["6  Verification", "Golden model, bit-exact simulation, Caravel interface test"],
       ["7  SKY130 physical design", "Flop-VMEM attempt, SRAM redesign, routing: model size and banked ROM, results"],
       ["8  Capabilities", "Interface, throughput, power, area, firmware"],
       ["9  Issues, risks and limits", "Everything known to be missing, uncertain or wrong"],
       ["10  Path to fabrication", "SKY130 (Caravel shuttle) and 2 nm"],
       ["11  Reproduction", "Environment and commands"],
       ["A  File map", "Where everything lives"]], [0.32, 0.68])

    # ---- 1 summary
    H1("1  Summary")
    P("The project designs <b>model-on-silicon (MoS)</b> LLM accelerators: chips whose neural-network weights are "
      "hardwired into the silicon as ROM, with all working state (activations, recurrent state, KV cache) in on-die "
      "SRAM, and no external DRAM. One process-independent SystemVerilog design (<font name='DVM'>rtl/chip/</font>) "
      "runs a NemotronH-architecture model (Mamba-2 + mixture-of-experts + attention) one token at a time.")
    H3("What exists and is verified")
    B([
        "<b>Generic full-chip RTL</b>: a microcoded vector machine with matvec, vector/norm, conv, Mamba-2 SSM, "
        "attention and MoE-router units. Everything model-specific (weights, constants, tables, microcode) is a ROM "
        "generated from a compiled model image.",
        "<b>Bit-exact golden model</b> (<font name='DVM'>mos/chip/isa.py</font>) and a compiler from a Hugging Face "
        "checkpoint to a chip image (<font name='DVM'>mos/chip/compile_chip.py</font>).",
        "<b>Nemotron 3 Nano 30B-A3B</b> compiled to a 31.6 B-weight ROM image; the RTL configured for it is "
        "bit-exact against the golden model with the real weights (2 tokens, 92 M cycles each).",
        "<b>MOS-NanoH</b>: a model with Nemotron's architecture, trained for this project, built into a SKY130 chip "
        "for ChipFoundry's Caravel user area (2.92 × 3.52 mm). The first, 366k-parameter version did not route "
        "in that area; the tapeout version has <b>98k parameters</b> and is trained with int4 quantization-aware "
        "fine-tuning (§5). The 366k model is archived for a larger die.",
        f"<b>SKY130 layout (new in this revision)</b>: VMEM in 3 OpenRAM SRAM macros instead of flip-flops, and the "
        f"weight ROM split into 48 separately synthesized banks, which is what made global routing close (§7.3). "
        f"The RTL stays bit-exact, the Caravel host interface is tested, and place-and-route {sr['status_short']}. "
        f"Newest: the SRAM read data is registered (a 3-clock unit step), which lifts the clock from 10 to "
        f"{MHZ:.0f} MHz; the layout was redone and closes timing at {MHZ:.0f} MHz (§4, §7.3).",
    ])
    H3("Headline numbers, MOS-NanoH on SKY130")
    T([["Metric", "Value"],
       ["Die / core", f"{R['die_um'][0] / 1000:.2f} × {R['die_um'][1] / 1000:.2f} mm (Caravel user area 2.92 × 3.52 mm)"],
       ["Model", "MOS-NanoH s98k: 5 layers (Mamba-2, MoE, Mamba-2, attention, MoE), d_model 64, 64 characters"],
       ["Hardwired weights", "97,280 INT4 + group multipliers, as standard-cell logic in 48 ROM banks"],
       ["Working memory (VMEM)", "3,786 words (5,066 bytes) in 3 × 2 KB OpenRAM macros"],
       ["Standard-cell area", f"{sr['synth_cell_area_mm2']:.2f} mm² after synthesis; {sr['final_cell_area_mm2']:.2f} mm² "
                              f"after P&R ({sr['final_util_pct']:.0f}% of the core incl. macros; spread out for routing)"],
       ["Clock", f"{sr['clock_mhz']:.0f} MHz target ({sr['timing_summary']})"],
       ["Throughput", f"~{CLK_TOK / 1000:.1f}k clocks/token (64-token mean) → <b>~{TPS:.0f} tokens/s at {MHZ:.0f} MHz</b> "
                      f"(first layout: ~{TPS_2:.0f} tokens/s at 10 MHz)"],
       ["Power (estimate)", sr["power_summary"]],
       ["Routing", sr["route_summary"]],
       ["Quality", "chip loss 0.790 nats/char vs 0.747 for its float weights; 88.7% top-1 agreement with float "
                   "(the archived 366k model: 0.624)"]],
      [0.28, 0.72])
    H3("Main open issues (details in §9)")
    B([
        "The SRAM macros' timing models are <b>analytical estimates, not SPICE-characterized</b>, and only the "
        "typical corner exists. Clock the chip conservatively; Caravel's clock is programmable.",
        "The layout here is made with OpenROAD-flow-scripts. The submission itself has to be re-hardened in "
        "ChipFoundry's LibreLane flow and pass their precheck (DRC/LVS); that has not been run.",
        "<b>Antennas are not clean</b>: 452 nets violate antenna ratios on the routed wires of the current layout "
        "(ORFS only checks the global routes). LibreLane's diode insertion and antenna repair must clear them before "
        "submission.",
        f"Speed (improved in this revision): the SRAM read data is now registered, so a unit step takes three "
        f"clocks but logic fed by read data gets a full clock instead of half. The clock went from 10 to {MHZ:.0f} MHz "
        f"(f_max ≈ 28 MHz, set by the vec-LUT path), {TPS_2:.0f} → <b>{TPS:.0f} tokens/s</b>.",
        "Power numbers are estimates with an assumed switching activity; the earlier write-up's 2.9 mW came from "
        "OpenSTA's default activity, which left the logic almost idle, and understated power by ~2.5× (§9).",
        "Model quality evidence is small: MOS-NanoH is a toy (and the 98k version is weaker than the 366k one); "
        "Nemotron on the integer chip was checked on 8 tokens.",
        "2 nm needs a foundry partner and NDA PDK; this repository can only deliver the RTL hand-off package.",
    ])

    # ---- 2 concept
    H1("2  Concept: model-on-silicon")
    P("A conventional accelerator streams weights from DRAM/HBM for every token; decode speed is bound by memory "
      "bandwidth. A model-on-silicon chip removes the weight traffic entirely: the weights become part of the "
      "chip's mask set (as mask ROM or constant multipliers), so every multiply reads its weight locally. Taalas "
      "HC1 (the \"ChatJimmy\" demo) is the public reference: an 8 B model hardwired at ~17k tokens/s.")
    P("This project keeps that idea and adds a constraint: <b>no external memory at all</b>. The KV cache and every "
      "piece of state live in on-die SRAM. Two chip families share one compiler, RTL style and verification flow:")
    T([["", "MOS-1M (big)", "MOS-C (small, compacting)"],
       ["Goal", "full 1M-token context on chip", "unlimited session length on one die"],
       ["Model", "Qwen2.5-7B-Instruct-1M or a co-designed 8B hybrid", "Llama-3.2-3B / 1B"],
       ["KV on die", "1M tokens INT4 (~15 GB SRAM)", "32k-token budget (~0.9 GB) + Compaction Engine"],
       ["Size (estimate)", "~4,000–7,000 mm²: 5–8 chiplets or wafer-scale", "~370–815 mm², one die"],
       ["Decode (estimate)", "~11.7k tok/s at 1M (Qwen), ~15.5k (hybrid)", "~12–14k tok/s over a 1M-token session"]],
      [0.2, 0.4, 0.4])
    P("These are outputs of <font name='DVM'>perf_model.py</font> (every constant tagged EST). Key findings of the "
      "modelling and research so far:")
    B([
        "<b>At long context, attention, not weights, dominates.</b> For a 32 B hybrid at 1M context there are 206 G "
        "attention MACs per token against 32 G weight MACs. Hardwiring weights speeds up about 1/7 of the work; the "
        "rest needs a shared attention fabric over all SRAM banks (<font name='DVM'>docs/MOS-32B-1M.md</font>).",
        "<b>A dense 32 B model at 1M context is not buildable</b> (68.7 GB of KV, more than a Cerebras wafer). A "
        "3:1 DeltaNet:attention hybrid needs 17.2 GB, about 8–10 reticle dies, ~1 kW per user, $150–300 M NRE.",
        "<b>Compaction research (Stage 1):</b> attention-score eviction and merging keep only recent facts in a "
        "passkey test (needle at 10% depth: 0/16 for every policy); summarize-plus-pinning became the primary "
        "Compaction Engine policy. RoPE-on-read re-indexing cost no accuracy.",
    ])

    # ---- 3 numerics
    H1("3  Numerics and weight storage")
    P("Every arithmetic step is integer and specified bit-exactly in Python (<font name='DVM'>mos/numerics.py</font>, "
      "<font name='DVM'>mos/chip/isa.py</font>); the RTL must match it bit for bit.")
    T([["Tensor", "Format", "Why"],
       ["Weights", "INT4 q × hardwired UINT8 multiplier k per 64 input columns × per-row unit scale",
        "One scale per row cost +56% perplexity on Nemotron; per-64 groups cost +4.6%"],
       ["Activations", "static-scale fixed point: int8 (A8) or int16 everywhere (A16)",
        "Static scales make every requant factor a compile-time constant. Nemotron needs A16"],
       ["Requant", "sat((acc·M + 2^(SH−1)) >> SH), M 16-bit, SH 6-bit, hardwired per row", "No stored scales"],
       ["Residual", "int16, one scale per layer with a rescale between layers",
        "Nemotron's residual spans ~0.01 to ~1000 across layers"],
       ["Nonlinearities", "256-entry tables (int8) or 257-knot interpolated tables (int16)",
        "Exact for int8 inputs"],
       ["RMSNorm γ", "kept as per-channel constants in the norm unit (not folded)",
        "Folding γ≈1e-6 channels into the next matrix gave 42% error on a Nemotron layer"]],
      [0.15, 0.45, 0.40])
    H2("ROM vs constant-multiplier matvecs")
    P("<font name='DVM'>mos/weights2rtl.py</font> emits two matvec styles with the same interface. Measured with "
      "Yosys (generic CMOS estimate):")
    T([["Unit", "Cycles/matvec", "Transistors", "Transistors/weight"],
       ["const 16×16", "1", "228,694", "893"],
       ["rom 16×16, 4 lanes", "65", "31,778", "124"],
       ["const 64×64", "1", "2,185,382", "534"],
       ["rom 64×64, 8 lanes", "513", "87,660", "21"],
       ["rom 64×64, 16 lanes", "257", "103,360", "25"]], [0.34, 0.2, 0.23, 0.23])
    P("At LLM scale the binding limit is how many weights fit, not raw throughput, so the <b>ROM style</b> (shared MAC "
      "lanes streaming a hardwired ROM) is used for all large matrices. Real mask ROM is about one device per bit; "
      "the ROM synthesized into logic gates here (as on the SKY130 chip) is the pessimistic case.")

    # ---- 4 RTL
    H1("4  The full-chip RTL")
    FIGURE(f_blk, 170, "Figure 1. Block diagram of the SKY130 build. The same mos_chip RTL is used for Nemotron, "
           "where the ROMs are behavioral macros and VMEM is flops (VM_SRAM = 0).")
    P("<font name='DVM'>mos_chip.sv</font> is a microcoded vector machine. The sequencer steps a program counter "
      "through a microcode ROM (<font name='DVM'>mos_prog</font>); each instruction has 16 32-bit fields and is "
      "executed by exactly one unit, which reads and writes the single working memory VMEM. One pass through the "
      "microcode processes one token; <font name='DVM'>END</font> increments the position and raises "
      "<font name='DVM'>done</font> with the argmax next token.")
    T([["Op", "Unit", "Purpose"],
       ["MATVEC", "matvec", "y = requant(Σ_g k_g Σ_j q·x); flags: accumulate into residual, int16 output, MoE "
                            "indirection (tensor id += expert slot × stride)"],
       ["EMBED", "matvec", "copy one embedding row into the int16 residual"],
       ["NORM", "vec", "(grouped) RMSNorm: 256-entry rsqrt table and per-channel γ"],
       ["LUT", "vec", "SiLU, relu², ...: int8-indexed or int16-interpolated table"],
       ["EWMUL", "vec", "elementwise or scalar multiply + requant (also the per-layer residual rescale)"],
       ["CONV", "conv", "Mamba-2 depthwise causal conv1d (k = 4), history kept in VMEM"],
       ["SSM", "ssm", "Mamba-2: per-head dt and exp(dt·A) tables, state update, y = C·s + D·x"],
       ["ATTN", "attn", "write K/V, two-pass softmax (max, then exp + reciprocal tables), P·V; sliding-window KV"],
       ["ROUTER", "router", "sigmoid scores + correction bias, top-k, normalise × routed scaling, sets eidx[]"],
       ["ARGMAX", "vec", "greedy next token"],
       ["END", "sequencer", "position++ and done"]], [0.12, 0.12, 0.76])
    H2("VMEM and the two clocking modes")
    P("VMEM holds every piece of state: activations, the SSM states, the conv history and the KV cache. It has "
      "16-bit words [0, R8) and 8-bit words [R8, VM_WORDS). Every unit computes its VMEM read address from its own "
      "registers and uses the read data in the same step. The <font name='DVM'>VM_SRAM</font> parameter selects how "
      "VMEM is built:")
    B([
        "<b>VM_SRAM = 0</b> (generic, Nemotron simulation): flip-flop arrays with a combinational read. One unit step "
        "per clock.",
        "<b>VM_SRAM = 1</b> (the first SKY130 layout): synchronous OpenRAM macros, which only return data one clock "
        "edge after the address is latched. Instead of rewriting six units for a read latency, the sequencer and "
        "units run on a gated clock <font name='DVM'>gclk</font> that passes every second clock edge, so one unit "
        "step spans two clocks. The unit RTL is unchanged and the results are bit-identical; the clock count per "
        "token doubles. But OpenRAM drives read data after the falling edge, so logic fed by it gets half a clock.",
        "<b>VM_SRAM = 2</b> (current SKY130/Caravel build): the same with a third cycle. The read data is registered "
        "at the end of cycle B and the units use it in cycle C, a full clock (Figure 2). 1.5× the clocks of "
        "VM_SRAM = 1 per token, but a 2.5× faster clock.",
    ])
    FIGURE(f_tim, 165, "Figure 2. One unit step with VM_SRAM = 2. Cycle A: the read address (from unit registers) "
           "settles and the SRAM read port latches it at the end of A. Cycle B: the macro drives the read data after "
           "the falling edge, and a register captures it at the end of B. Cycle C: the units compute from the "
           "registered data and update at the end of C, where the SRAM write port also latches the write. The array "
           "is written at the falling edge in the next A, before the next read is latched, so no forwarding is needed.")
    P("Details that make the scheme work:")
    B([
        "<b>Byte-packed layout:</b> 16-bit word a < R8 lives at byte 2a, 8-bit word a ≥ R8 at byte a + R8; row = byte "
        "/ 4, macro = row / 512. A 16-bit word never straddles a row. Writes use the macros' byte write mask. "
        "The macro count follows from the model: MOS-NanoH s98k needs 5,066 bytes, so 3 macros (6,144 bytes); the "
        "366k model needed 9,710 bytes (5 macros).",
        "<b>Port use:</b> port 1 (read-only) serves reads, port 0 serves writes. The two never touch the array on the "
        "same edge.",
        "<b>Host interface:</b> start / sequence-reset pulses and the token are held in full-rate registers until the "
        "next gclk edge, and <font name='DVM'>busy</font> is high while one is held (without that, a host polling "
        "busy right after a command could see 'idle' and send the next command too early: the 3-clock step exposed "
        "this as a lost token in simulation); <font name='DVM'>done</font> is reported for one clock.",
        "<b>Clock gate:</b> <font name='DVM'>mos_icg</font> is the SKY130 integrated clock-gating cell "
        "(<font name='DVM'>sky130_fd_sc_hd__dlclkp_4</font>) in synthesis and a latch + AND in simulation.",
        "<b>Timing constraints</b> (<font name='DVM'>constraint.sdc</font>): gclk is a generated clock (edges 1, 2, 7 "
        "of the clock), so unit-to-unit paths get three periods and the read address one period. The macro output "
        "gets half a period, but only to the read register (macro select and byte multiplexer); from the register "
        "to the units and the write port is a full period. Write-port paths launched by gclk get three periods via "
        "a multicycle constraint (the write port is held off in A and B). With VM_SRAM = 1 the read data itself "
        "had only half a period to reach the units and the write port, which set the first layout's clock.",
    ])

    # ---- 5 models
    H1("5  Models")
    T([["", "MOS-NanoH s98k (SKY130 chip)", "Nemotron 3 Nano 30B-A3B (2 nm hand-off)"],
       ["Layers", "5: Mamba, MoE, Mamba, Attention, MoE", "52 (23 Mamba, 23 MoE, 6 attention)"],
       ["d_model / vocabulary", "64 / 64 characters", "2,688 / 131,072"],
       ["Mixers", "Mamba-2 4 heads × 16 (2 groups, state 8); attention 4 heads × 16, 1 KV head; MoE 4 experts × 32 "
                  "(top-2) + shared 64", "Nemotron 3 Nano configuration"],
       ["Weights in ROM", "97,280", "31.57 B (verified image on the SD card)"],
       ["Instructions per token", "61", "1,029"],
       ["VMEM", "3,786 words (5,066 bytes)", "25.26 M words (50.5 MB)"],
       ["Activations", "int8 (A8)", "int16 everywhere (A16), per-layer residual scale"],
       ["MAC lanes", "8", "64"],
       ["Clocks per token (64-token mean)", f"~{CLK_TOK_FLOP / 1000:.1f}k (flop VMEM) / ~{CLK_TOK / 1000:.1f}k (SRAM VMEM, 3-clock step)",
        "~92 M with one engine"],
       ["ROM implementation", "case statements in 48 banks of 256 words → standard cells",
        "behavioral DPI macro reading the ROM image"]],
      [0.22, 0.36, 0.42])
    H2("MOS-NanoH: two sizes and quality")
    P("Both versions are trained on CPU on 30 MB of local documentation text (<font name='DVM'>experiments/nano/"
      "</font>, size presets in <font name='DVM'>nano_config.py</font>). The first version (h366k: d_model 128, "
      "364,800 matrix weights) is the model the earlier SKY130 runs used; its weight ROM could not be routed inside "
      "the Caravel area (§7), so it is archived in <font name='DVM'>experiments/nano/h366k/</font> and "
      "<font name='DVM'>build/nano_h366k/</font> for a larger die. The tapeout version (s98k) keeps the layer "
      "pattern and every block type and shrinks the widths to 98,048 matrix weights (27%).")
    P("At this size int4 weights cost much more: the float-trained s98k lost 0.32 nats/char on the chip (int16 "
      "activations recovered only 0.02, so the loss is in the weights). A 20-minute <b>quantization-aware "
      "fine-tune</b> fixes most of it: <font name='DVM'>train_nano.py --qat</font> runs the chip's exact grouped "
      "int4 quantizer (<font name='DVM'>mos.numerics.quantize_weights_grouped</font>, straight-through gradient) "
      "on every matrix the compiler quantizes and saves the float latent weights, which the compiler then "
      "quantizes to the same values. Held-out text (2,048 characters), teacher forced:")
    T([["", "Float", "Chip A8", "Chip next-char acc.", "Top-1 agree"],
       ["h366k (archived)", "0.570", "0.624", "81.4%", "93.3%"],
       ["s98k, float training", "0.652", "0.973", "71.7%", "80.7%"],
       ["<b>s98k + QAT (tapeout)</b>", "0.747", "<b>0.790</b>", "77.4%", "88.7%"]],
      [0.3, 0.13, 0.15, 0.22, 0.2])
    P("(Loss in nats/char. After QAT the \"float\" column is the latent weights without quantization, which the "
      "model no longer targets.) The 366k model's greedy continuation of \"the software is provided \" is "
      "<i>\"as is\" ... of any kind, express or implied, including but not limited to the warranties o...</i>: it "
      "learned the license text that dominates its corpus. Both are demonstrators of the architecture, not useful "
      "assistants.")
    H2("Nemotron 3 Nano on the integer chip")
    P("The real model is compiled to a mask-ROM image (two 80 Gbit weight dies at next-generation ROM density; ~5 "
      "at HC1-class density). Weight format INT4 + 8-bit multiplier per 64 columns: perplexity 6.37 vs 6.16 for "
      "BF16 (+3.4%), 83.6% top-1 agreement (128 tokens, weights quantized, activations BF16). Making the "
      "all-integer chip work needed three numerics changes, all in the RTL: int16 activations everywhere (int8 gave "
      "0–38% top-1 agreement), a per-layer residual scale, and per-head SSM state / per-group output scales. Running "
      "fully on the integer golden model for 8 tokens: 6/8 (75%) top-1 agreement with the float model.")

    # ---- 6 verification
    H1("6  Verification")
    P("The golden executor <font name='DVM'>mos/chip/isa.py</font> is the specification. "
      "<font name='DVM'>rtl/chip/sim_chip.py</font> generates the ROMs from a chip image, builds the testbench with "
      "Verilator 5 and checks three things: the whole VMEM after every instruction of the first tokens, a VMEM "
      "checksum after every token, and every output token.")
    T([["Check", "Result"],
       ["Float reference vs Hugging Face NemotronH (random MOS-NanoH)", "max relative error 7.8e-7"],
       ["<b>RTL vs golden, s98k (QAT), flop VMEM, 64 tokens</b>", "<b>bit-exact</b> (120 VMEM snapshots, 64/64 "
                                                       f"checksums, 0 token mismatches); {CLK_TOK_FLOP:,} clocks/token"],
       ["<b>RTL vs golden, s98k (QAT), SRAM VMEM with registered read (3-clock step), 48-bank weight ROM, 64 tokens</b>",
        f"<b>bit-exact</b> (same checks; VMEM read out of the SRAM models); {CLK_TOK:,} clocks/token. The ROM "
        "source is byte-identical to the synthesized one"],
       ["RTL vs golden, s98k, SRAM VMEM with the 2-clock step of the first layout (16 tokens)",
        f"bit-exact; {CLK_TOK_2:,} clocks/token (64-token mean)"],
       ["<b>Caravel core (Wishbone at random clock phases + GPIO), s98k, 3-clock step</b>",
        "<b>64/64 tokens</b> identical to the golden-checked run (<font name='DVM'>caravel/run_tb_caravel.sh</font>)"],
       ["Banked vs monolithic weight ROM (12 and 48 banks)", "bit-exact"],
       ["h366k: flop and SRAM VMEM 64 tokens, Caravel 64/64, A16 + per-layer residual, DPI ROMs",
        "bit-exact (earlier revision)"],
       ["RTL vs golden, Nemotron 3 Nano, real weights, 2 tokens × 92 M cycles",
        "bit-exact (25.3 M-word VMEM identical after token 0)"]], [0.52, 0.48])
    P("The Nemotron check caught a real bug: the rounding helper overflowed when the shift was at least its width "
      "(rows with near-zero weights get SH = 63), turning values that should round to 0 into −1. It is fixed in "
      "<font name='DVM'>mos_lib.sv</font>.")
    P("<b>Not yet done:</b> gate-level simulation of the synthesized netlist, simulation with OpenRAM's own "
      "Verilog model (the project uses a delay-free model with identical port timing), and post-layout timing "
      "simulation.")

    # ---- 7 physical
    H1("7  SKY130 physical design")
    P("Flow: Yosys + ABC synthesis to <font name='DVM'>sky130_fd_sc_hd</font> (<font name='DVM'>rtl/chip/sky130/"
      "synth.sh</font>), then OpenROAD-flow-scripts (ORFS, commit 19326a2; OpenROAD 2.0-12381) floorplan → "
      "placement → clock-tree synthesis → global and detailed routing → GDS, driven step by step by "
      "<font name='DVM'>run_pnr_full.sh</font>. The die is 2.90 × 3.50 mm, inside the Caravel user area.")
    H2("7.1  First attempt: 366k model, VMEM in flip-flops (failed to route)")
    T([["Stage", "Result"],
       ["Synthesis", f"{OLD['cell_area_mm2']:.2f} mm² of cells, 395,016 cells. VMEM = 77,680 enable flip-flops "
                     "(2.33 mm², 52%) plus a ~0.30 mm² read multiplexer"],
       ["Placement", "the resizer inserted 39,494 buffers on 192k slew-violating nets (VMEM broadcast nets), raising "
                     "utilization from 46% to 67% (130–160% locally) → detailed placement failed (DPL-0036); fixed "
                     "with an incremental re-spread"],
       ["Timing", "25 MHz impossible: the one-cycle SSM state update (four chained multipliers, three runtime barrel "
                  "shifters, saturate, VMEM write) is ~71 ns after placement; met at 10 MHz (+28.6 ns slack)"],
       ["Clock tree", "81,370 sinks → 7,717 buffers, depth 9–10. ORFS's report_clock_skew hung for > 1.5 h "
                      "(worked around)"],
       ["Global routing", "<b>failed</b>: ~214k overflowing routing cells after 10 iterations, spread evenly over the "
                          "die. Wirelength ≈ 53 m vs ≈ 55–60 m of usable tracks after the power grid"]],
      [0.18, 0.82])
    P("The flop array was the problem: half the cell area, a 77k-bit read multiplexer converging on one 16-bit bus, "
      "77k clock sinks and broadcast write nets to every bit. That was the diagnosis at the time. Three fixes were "
      "considered: latch-based VMEM (half the area, still the multiplexer), SRAM macros (removes the array's wiring "
      "entirely, needs synchronous reads) and a smaller model. SRAM macros were chosen; §7.3 shows the flop array "
      "was only part of the problem.")
    H2("7.2  The SRAM redesign")
    B([
        "<b>Macro:</b> <font name='DVM'>sky130_sram_2kbyte_1rw1r_32x512_8</font> from efabless/sky130_sram_macros "
        "(OpenRAM; 512 × 32 bit, byte write mask, one read/write and one read port; 683.1 × 416.5 µm; "
        "<font name='DVM'>vccd1</font>/<font name='DVM'>vssd1</font> power pins, Caravel's convention). It is a "
        "widely used OpenRAM configuration in Caravel projects. ORFS ships a larger 128×256 macro "
        "(1.14 × 0.63 mm per 32 kbit); for the 366k model's 9.7 KB, five 2 KB macros were smaller in total (1.42 vs 2.17 mm²).",
        "<b>Placement:</b> one column of macros on the left edge of the core (five for the 366k model, three for "
        "s98k; pins on their top and bottom edges face ~111 µm routing channels); the standard cells use the rest of "
        "the die. The macros block metal 1–4; only metal 5 crosses them.",
        "<b>Power:</b> the macros' rings connect to the core's metal-4/metal-5 grid; OpenROAD's power-grid check "
        "reports every VDD and VSS stripe connected.",
        "<b>RTL:</b> §4 (two-clock step). <b>Clock:</b> first targeted at 20 MHz, which failed after placement by "
        "9.5 ns: logic fed by SRAM read data only gets half a period (25 ns), and the worst such path (vec unit, "
        "through the LUT ROM to the write port) needs ~34.5 ns. Retargeted to <b>10 MHz</b>: half a period is 50 ns, "
        "leaving ~15 ns for the SRAM's real access time, which the analytical model does not capture. That was "
        f"the first routed layout (§7.3, run G). The current build registers the read data (§4, VM_SRAM = 2) and "
        f"runs at <b>{MHZ:.0f} MHz</b> (§7.4).",
    ])
    FIGURE(f_area, 160, "Figure 3. Silicon area after synthesis (before placement buffering). Moving VMEM into SRAM "
           "removes 2.9 mm² of flip-flops and multiplexers; the 98k model takes the standard cells from 1.58 to "
           f"{SR['synth_cell_area_mm2']:.2f} mm² and the macros from 5 to 3.")
    H2("7.3  Routing: the weight ROM, model size, ROM banking and cell padding")
    P("With VMEM in SRAM, the 366k design still did not route. Every global-routing run left about 200k overflowing "
      "routing cells (gcells), whatever the placement: density 0.45 with routability-driven placement gave 290k, "
      "density 0.70 with an incremental re-spread 213k → 207k (iterations 5 → 10). Cutting the placed wirelength "
      "from 72.6 m to 48.8 m did not change the overflow. The router's real capacity after the power grid, the "
      "macros and its 20% layer derating is only ~45 m, and the congested cells were ~2.8× oversubscribed. The "
      "cause was the hardwired weight ROM: 1.45 Mbit of int4 weights synthesized into random logic. "
      "With the user's agreement the model was cut to 98k weights (§5) and the 366k model archived.")
    P("The 98k design still had a single hotspot, not die-wide congestion. The ROM's port nets located it: the "
      "weight ROM next to the matvec unit. Synthesized as one module, the ROM is 32 output functions of 14 "
      "address bits that ABC optimizes together, so the logic is shared across the whole ROM and the placer packs it "
      "into one tightly wired cluster. Spreading the cells does not help, because the nets just get longer. "
      "The fix is in the ROM generator (<font name='DVM'>gen_chip.py banked_rom</font>): split the "
      "weight ROM by its high address bits into banks, each its own module (so ABC optimizes each bank separately), "
      "and select the bank output with a small multiplexer. It is functionally identical (bit-exact) and costs "
      "about 7% more cells. Total placed wirelength was ~6–7.5 m in every 98k run, so the problem was purely local.")
    T([["98k-model run", "Weight ROM", "Placement", "Overflowing gcells (iteration 5 → later)"],
       ["A", "monolithic", "density 0.70", "50,637"],
       ["B", "monolithic", "density 0.45, routability-driven", "81,442 (resizer buffers 5.8k → 19.3k)"],
       ["C", "12 banks × 1,024 words", "density 0.70", "28,041 → 26,929"],
       ["D", "12 banks × 1,024 words", "density 0.50, layer adjustment 0.10", "17,903 → 16,280 (stalls)"],
       ["<b>E</b>", "<b>48 banks × 256 words</b>", "<b>density 0.40, layer adjustment 0.10</b>",
        "<b>502 → 62 → 6 → 0</b>"]], [0.14, 0.24, 0.3, 0.32])
    P("Run E closes global routing with no overflow on any layer (13.6 m of wire at 18.6% average track usage), "
      "but detailed routing then started at 668k violations (348k met1 shorts) and was still at 504k after two "
      "one-hour iterations: the ROM banks pack cells so tightly that the lowest metal layer, which also carries the "
      "power rails and most pin access, runs out of room between cells. Two placement and routing settings fix "
      "this: <b>cell padding</b> (empty sites left on each side of every cell during placement) and a stronger "
      "global-routing derating on met1 and met2 (0.30 / 0.20 instead of 0.10), so the global router does not "
      "promise met1 capacity the detailed router cannot use.")
    T([["Run", "Padding (sites/side)", "Global route", "Detailed-route violations by iteration"],
       ["E", "0", "0 overflow", "668,105 → 504,077 (~1 h per iteration; stopped)"],
       ["F", "2", "0 overflow", "269,023 → 9,438 (iter. 7) → 423 → ~140, stalls in one 200 × 120 µm spot of "
                                "high-fanout bank-select nets"],
       ["<b>G</b>", "<b>3</b>", "<b>0 overflow</b>", "<b>228,734 → 21,660 → 1,003 → 100 → 6 → 0</b> (21 iterations, ~75 min)"]],
      [0.08, 0.17, 0.15, 0.6])
    P("Run G routes with no DRC violations and reaches GDS. Its settings are now the defaults in "
      "<font name='DVM'>config.mk</font> (<font name='DVM'>PLACE_DENSITY</font> 0.40, "
      "<font name='DVM'>ROUTING_LAYER_ADJUSTMENT</font> 0.10 with met1 0.30 / met2 0.20, cell padding 3, plus the "
      "re-spread after resizing) and in <font name='DVM'>gen_chip.py</font> (bank size 256 words). The design uses "
      "about a quarter of the core: for a model-on-silicon chip in standard-cell ROM, wires, not cells, limit how "
      "many weights fit.")
    P("<b>Post-route repair (run G, the first layout).</b> The final report extracts the real wire parasitics (OpenRCX). On the routed wires, "
      "86 drivers of long ROM bank-select and address nets (0.7–0.95 mm, fanout ~20) were over the 1.5 ns slew "
      "limit (1,233 pins, worst 2.37 ns) and 86 over max capacitance. The flow's own repair works from placement and "
      "global-route estimates, which put these nets' wire capacitance 2.5–3× below extraction: coupling between "
      "the densely packed ROM wires is not in the estimate. <font name='DVM'>post_route_eco.tcl</font> repairs only "
      "the nets that fail after extraction (all other nets marked dont-touch, wire capacitance scaled 3×), then "
      "re-legalizes and re-routes. Two rounds added 291 buffers on 275 nets and resized 27 cells; detailed routing "
      "closed again with 0 violations. Slew violations fell from 1,233 to 45 pins, capacitance from 86 to 1, and "
      "setup slack rose to +23.0 ns.")
    P("<b>Antennas are not clean.</b> ORFS checks antenna ratios only on the global routes, where 8 nets failed. "
      "Checking the routed wires (now <font name='DVM'>antenna_dr.tcl</font>, run by the flow) shows 430 failing "
      "nets in the first routed layout and 677 nets (790 gate pins) in the repaired one, mostly side-area ratios on "
      "met1 and met3. Diodes added after routing did not help: the router connected them through met3, and a diode "
      "only protects the wire it is connected to at or below its own layer. Antenna repair is therefore left to the "
      "submission flow (LibreLane hardening, §10), which inserts diodes before routing; see §9.")
    P(f"<b>Run H: registered read data, {MHZ:.0f} MHz (the current layout).</b> The same settings with the "
      "three-clock step (§4, VM_SRAM = 2) and a 40 ns clock. Synthesis is unchanged in size (1.20 mm²). Placement "
      "met timing with +3.5 ns and clock-tree synthesis with +2.5 ns; the critical path is now the SRAM read "
      "register through the vec unit's LUT ROM to the SRAM write port (~35 ns in one clock), so f_max is about "
      "28 MHz. Detailed routing converged like run G (230,428 → 21,373 → 1,487 → 97 → 15 → 0 in 23 iterations). "
      "No post-route repair was run on this layout, so its slew and antenna counts are the flow's own "
      "(table below); the post_route_eco.tcl rounds of run G would apply unchanged.")
    H2("7.4  Results (98k model, SRAM VMEM with registered read, banked ROM; run H)")
    T([["Stage", "Result"]] + [[k, v] for k, v in sr["table"]], [0.22, 0.78])
    FIGURE(f_fp, 115, "Figure 4. Final placement: the three SRAM macros (orange) and standard-cell area density "
           "(blue: fraction of each 40 × 40 µm bin covered by cells).")

    # ---- 8 capabilities
    H1("8  Capabilities")
    P("The MOS-NanoH chip is a complete, self-contained character-level language model: give it a character, it "
      "returns the most likely next character and updates its internal state (SSM states, conv history and a "
      "32-slot sliding-window KV cache) so the next token sees the whole history.")
    T([["Capability", "Detail"],
       ["Model", "NemotronH architecture (Mamba-2 SSM + MoE with 4 routed experts, top-2, + shared expert + GQA "
                 "attention), 5 layers, d_model 64, 98k weights, 64-symbol vocabulary"],
       ["Context", "unbounded for the Mamba layers (recurrent state); attention sees a 32-token sliding window"],
       ["Decoding", "greedy (argmax). No sampling unit"],
       ["Host interface 1", "Wishbone slave at 0x3000_0000 for Caravel's RISC-V management core: 0x00 write token, "
                            "0x04 sequence reset, 0x08 status {pos, gpio_mode, done, busy}, 0x0C next token"],
       ["Host interface 2", "standalone GPIO mode (io[25] = 1): token in on io[13:8], start io[14], reset io[15]; "
                            "next token on io[21:16], busy io[22], done toggles on io[23]"],
       ["Interrupt", "irq[0] = done"],
       ["Throughput", f"~{CLK_TOK / 1000:.1f}k clocks/token: ~{TPS:.0f} tokens/s at {MHZ:.0f} MHz (Caravel's clock "
                      "is programmable; slower always works)"],
       ["Power", sr["power_summary"]],
       ["State reset", "sequence reset clears all of VMEM (3,786 steps) and the position counter; the SRAM is "
                       "undefined at power-up, so firmware must issue a sequence reset first"]],
      [0.2, 0.8])
    P("Minimal Caravel firmware (C):")
    CODE("#define MOS ((volatile uint32_t*)0x30000000)\n"
         "MOS[1] = 1;                                 // new sequence (clears VMEM)\n"
         "for (char *p = prompt; *p; p++) { MOS[0] = idx(*p); while (MOS[2] & 1); }\n"
         "for (int i = 0; i < n; i++) { int t = MOS[3]; putchar(vocab[t]); MOS[0] = t; while (MOS[2] & 1); }")
    P("<b>The same RTL at scale.</b> Configured for Nemotron 3 Nano, one engine with 64 MAC lanes takes ~92 M clocks "
      "per token. A product-class chip (thousands of tokens/s) would replicate the matvec, SSM and attention engines "
      "per layer (on the order of 10^4 MAC lanes across dies), use mask-ROM macros for the weights and SRAM "
      "macros for VMEM.")

    # ---- 9 issues
    H1("9  Issues, risks and limits")
    P("Severity: <b>High</b> = can stop a working chip or invalidate a claim; <b>Medium</b> = needs work before "
      "tapeout or limits the result; <b>Low</b> = known limitation.")
    rows = [["#", "Severity", "Issue", "Consequence / what to do"]]
    for i, (sev, a, b) in enumerate(ISSUES, 1):
        rows.append([str(i), sev, a, b])
    T(rows, [0.04, 0.1, 0.38, 0.48])

    # ---- 10 fabrication
    H1("10  Path to fabrication")
    H2("SKY130 through a ChipFoundry Caravel shuttle (you can do this)")
    B([
        "Create a project from ChipFoundry's <font name='DVM'>caravel_user_project</font> template and install their "
        "PDK (sky130A), LibreLane and Caravel with <font name='DVM'>make setup</font>.",
        "Copy <font name='DVM'>rtl/chip/*.sv</font>, <font name='DVM'>rtl/chip/sky130/mos_vmem_sram.sv</font>, "
        "<font name='DVM'>build/nano/rtl/gen/*</font> and <font name='DVM'>mos_caravel_core.sv</font> into "
        "<font name='DVM'>verilog/rtl/</font>; replace the wrapper with ours. Add the SRAM macro "
        "(<font name='DVM'>sky130_sram_2kbyte_1rw1r_32x512_8</font>, which the template's PDK setup provides or "
        "<font name='DVM'>get_sram.sh</font> fetches) to the LibreLane macro list.",
        "Harden <font name='DVM'>mos_caravel_core</font> with LibreLane using this layout's die, clock, macro "
        "placement and SDC, then the wrapper. Our ORFS result is the feasibility and timing reference.",
        "Run <font name='DVM'>make precheck</font> (DRC, LVS, XOR) and a gate-level simulation; replay the "
        "<font name='DVM'>sim_chip.py</font> vectors through the Caravel testbench.",
        "Submit. Recent public reporting puts a Caravel slot at ~$15k for ~100 chips.",
    ])
    H2("2 nm (needs a foundry partner)")
    P("There is no public 2 nm PDK (TSMC N2, Samsung SF2, Intel 18A and Rapidus are all under NDA, and a mask set "
      "costs tens of millions of dollars). The deliverable is the process-independent RTL plus the Nemotron "
      "configuration and ROM bit image on the SD card. A partner would replace the behavioral ROMs with their "
      "mask-ROM compiler output from the same bits, replace VMEM with their SRAM macros (the VM_SRAM interface added "
      "in this revision is the template), replicate engines for throughput, and harden with their PDK.")

    # ---- 11 reproduction
    H1("11  Reproduction")
    H2("Environment (this machine: WSL2 Ubuntu 26.04, 31 GB RAM, 12 cores)")
    CODE("python3 -m venv .venv && .venv/bin/pip install numpy           # + torch/transformers for model work\n"
         "# EDA, user space under ~/eda (see CONTINUE.md):\n"
         "#   micromamba env 'openroad': litex-hub openroad=2.0_12381_g01bba3695, yosys 0.38, fmt=8\n"
         "#   micromamba env 'klayout' (conda-forge klayout 0.30); ORFS cloned at ~/eda/orfs-2024 @ 19326a2\n"
         "#   ~/eda/orfs-env.sh exports FLOW_HOME, OPENROAD_EXE, OPENSTA_EXE, YOSYS_CMD, KLAYOUT_CMD, ...\n"
         "rtl/chip/sky130/get_sram.sh                                     # OpenRAM macro -> ~/eda/sram")
    H2("Model (CPU)")
    CODE(".venv/bin/python experiments/nano/train_nano.py --minutes 60 --out experiments/nano/s98k_fp   # float\n"
         ".venv/bin/python experiments/nano/train_nano.py --init experiments/nano/s98k_fp --qat \\\n"
         "    --minutes 20 --lr 1e-3 --warmup 100                                  # QAT -> experiments/nano\n"
         ".venv/bin/python -m mos.chip.build_nano                               # -> build/nano/image.pkl\n"
         "# the archived 366k model: MOS_NANO_DIR=experiments/nano/h366k ... --out build/nano_h366k")
    H2("Verify, synthesize, place and route")
    CODE(".venv/bin/python rtl/chip/sim_chip.py build/nano/image.pkl            # flop VMEM, bit-exact check\n"
         ".venv/bin/python rtl/chip/sim_chip.py build/nano/image.pkl --sram     # SRAM VMEM, bit-exact check\n"
         "# ROM banking: gen_chip.py --wrom-bank-aw N or $MOS_WROM_BANK_AW (default 8 = 256-word banks)\n"
         "rtl/chip/caravel/run_tb_caravel.sh                                     # Wishbone/GPIO test\n"
         "source ~/eda/orfs-env.sh && rtl/chip/sky130/synth.sh                  # ~15 min -> out/1_synth.v\n"
         "rtl/chip/sky130/run_pnr_full.sh            # floorplan .. GDS (~3 h; detailed route ~18 GB RAM)\n"
         ".venv/bin/python rtl/chip/sky130/collect_results.py                    # -> docs/pnr_results.json\n"
         ".venv/bin/python docs/make_docs_pdf.py                                 # -> docs.pdf")

    # ---- appendix
    H1("A  File map")
    T([["Path", "What"]] + FILES, [0.4, 0.6])

    doc = SimpleDocTemplate(os.path.join(ROOT, "docs.pdf"), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=16 * mm, title="MoS LLM ASIC: technical write-up",
                            author="llm-asic project")

    def footer(canv, d):
        canv.saveState()
        canv.setFont("DV", 7.5)
        canv.setFillColor(INK2)
        canv.drawString(18 * mm, 9 * mm, "MoS LLM ASIC: technical write-up")
        canv.drawRightString(A4[0] - 18 * mm, 9 * mm, f"{d.page}")
        canv.restoreState()

    doc.build(story, onFirstPage=lambda c, d: None, onLaterPages=footer)


ISSUES = [
    ("High", "OpenRAM macro timing is <b>analytical</b> (generator estimate, not SPICE), typical corner only "
             "(TT, 1.8 V, 25 °C)",
     "STA results involving the SRAM are not sign-off quality. Clock conservatively (the design is fully "
     "synchronous, so a slower clock always works); Caravel's clock is programmable"),
    ("High", "No DRC/LVS sign-off has been run (ORFS on SKY130 does not run the foundry Magic/Netgen decks)",
     "Re-harden in ChipFoundry's LibreLane flow and pass <font name='DVM'>make precheck</font> before submitting"),
    ("High", "This project has no silicon evidence for the OpenRAM macro (its behaviour across process, voltage "
             "and temperature is unverified here)",
     "Check ChipFoundry's current recommendation and measured data for SRAM macros. Mitigation in the design: VMEM is behind one "
     "module (mos_vmem_sram), so swapping the macro is local"),
    ("High", "The ORFS layout has 452 antenna-violating nets (491 gate pins) on the routed wires (the first "
             "layout: 430, and 677 after its post-route repair); the flow checks only the global routes. "
             "Post-route diodes were connected through met3 and did not help",
     "Antenna damage is a yield risk, so this must be clean before submission: re-harden in LibreLane with its "
     "diode insertion and antenna repair and check with its sign-off antenna step"),
    ("Medium", "Only the typical standard-cell corner is analysed by this ORFS platform",
     "Run multi-corner (SS/FF, temperature) STA in the submission flow"),
    ("Low", "Speed: the clock is now limited by the vec-LUT path (SRAM read register → LUT ROM → write port, ~35 ns "
            "in one clock), f_max ≈ 28 MHz. (The first layout's half-clock read path, which held it at 10 MHz, "
            "is fixed by the registered read data.)",
     "Pipelining the vec LUT (a fourth cycle per step only for LUT ops) would be next; the SSM chain (~71 ns) "
     "now has three clocks and is not critical below ~40 MHz"),
    ("Medium", "Power is an estimate with an assumed uniform switching activity (5–20% of nets toggle per clock). "
               "The earlier write-up's 2.9 mW used OpenSTA's default activity, which barely propagates through the "
               "gated clock and left the logic at ~0; recomputed for that layout at 10% activity it is ~7 mW",
     "Measure activity from a gate-level simulation (VCD/SAIF of the sim_chip.py vectors) in the submission flow; "
     "power.tcl reports the 5/10/20% points meanwhile"),
    ("Medium", "No gate-level or post-layout simulation yet; simulation uses a delay-free SRAM model",
     "Run the sim_chip.py vectors on the netlist with SDF in the submission flow"),
    ("Medium", "The Caravel user_project_wrapper has not been hardened; the macro is the core only",
     "LibreLane wrapper hardening with Caravel's power pins (vccd1/vssd1) is the remaining integration step"),
    ("Medium", "Hardwired weights are synthesized standard-cell logic (no SKY130 ROM compiler); their wiring, "
               "not their area, limits the model: 366k weights did not route in the Caravel area, 98k do (with "
               "48 ROM banks and a ~25% utilized core)",
     "The 366k model is archived (experiments/nano/h366k, build/nano_h366k) for a larger die (e.g. OpenFrame) or a "
     "process with a ROM compiler. Larger models need a mask-ROM macro"),
    ("Medium", "Model quality: the 98k tapeout model is clearly weaker than the 366k one (chip loss 0.790 vs 0.624 "
               "nats/char) and needed quantization-aware training",
     "Acceptable for an architecture demonstrator; a longer QAT run or a wider model on a bigger die would help"),
    ("Medium", "Model quality evidence is small (MOS-NanoH toys; Nemotron 8 tokens golden, 2 tokens RTL)",
     "A real benchmark needs a GPU machine (the golden executor runs ~1 min/token on CPU)"),
    ("Medium", "1,209 pins over the 1.5 ns max-slew limit and 51 over max capacitance on the extracted wires of "
               "the current layout (long ROM bank-select / address nets). Setup slack is +4.1 ns at 25 MHz with "
               "these slews included, but they are outside the cells' characterized range",
     "post_route_eco.tcl took the first layout from 1,233 / 86 to 45 / 1 in two rounds (~95 min each); run it "
     "on this layout, or leave it to LibreLane's repair"),
    ("Low", "VMEM is undefined at power-up", "Firmware must issue a sequence reset before the first token"),
    ("Low", "GPIO mode carries 6-bit tokens", "Enough for the 64-symbol vocabulary; Wishbone carries 32 bits"),
    ("Low", "Greedy decoding only", "Sampling (top-k + LFSR) is specified but not built"),
    ("Low", "ORFS tool issue: report_clock_skew hangs on large clock trees",
     "Patched locally in ~/eda (SKIP_CLOCK_SKEW_REPORT); not part of the repository"),
    ("Low", "The Nemotron image needs ~16 GB of mask ROM (2–5 dies) and 50.5 MB of VMEM",
     "A real Nemotron chip is a multi-die, funded-company project; this repo delivers its RTL and image"),
    ("Low", "Compaction Engine (MOS-C) research: eviction policies lose early facts",
     "Summarize + pinning is the redesigned primary policy; not yet implemented in RTL"),
]

FILES = [
    ["PLAN.md, ARCH.md", "chip families and stages; microarchitecture and design decisions"],
    ["perf_model.py", "area / speed model for MOS-1M, MOS-C and the 32B study"],
    ["docs/MOS-CHIP.md", "full-chip RTL report (models, verification, P&R §5)"],
    ["docs/NEMOTRON-ON-MOS.md, docs/MOS-32B-1M.md", "Nemotron compilation; 32B-at-1M study"],
    ["mos/numerics.py, mos/weights2rtl.py", "integer golden numerics; matvec RTL generator"],
    ["mos/compile_model.py, mos/rom_image.py", "Nemotron ROM image compiler / reader"],
    ["mos/chip/isa.py", "the chip spec: bit-exact golden executor"],
    ["mos/chip/compile_chip.py, fpref.py", "model → chip image compiler; float reference"],
    ["mos/chip/build_nano.py, build_nemotron.py", "build the MOS-NanoH and Nemotron chip images"],
    ["experiments/nano/", "MOS-NanoH corpus, training (presets, QAT), s98k tapeout weights; s98k_fp/ (float), "
                          "h366k/ (archived 366k model)"],
    ["build/nano/, build/nano_h366k/", "chip images + verified RTL runs (s98k tapeout; archived 366k)"],
    ["rtl/chip/mos_*.sv", "the RTL: top, units, helpers (mos_icg clock gate in mos_lib.sv)"],
    ["rtl/chip/gen_chip.py, gen_chip_dpi.py", "ROM generators (banked standard-cell case ROMs / DPI ROMs)"],
    ["rtl/chip/sim_chip.py, tb_chip.sv", "Verilator bit-exact verification (--sram for SRAM VMEM)"],
    ["rtl/chip/caravel/", "Caravel core, wrapper, tb_caravel.sv + run_tb_caravel.sh"],
    ["rtl/chip/sky130/mos_vmem_sram.sv", "VMEM in OpenRAM macros"],
    ["rtl/chip/sky130/sim/", "simulation model of the SRAM macro"],
    ["rtl/chip/sky130/synth.sh, config.mk, constraint.sdc", "synthesis; ORFS configuration; timing constraints"],
    ["rtl/chip/sky130/macro_place.tcl, pdn.tcl, get_sram.sh", "macro placement; power grid; macro download"],
    ["rtl/chip/sky130/run_pnr_full.sh, respread.tcl, fastroute.tcl", "P&R driver (FLOW_VARIANT, NETLIST, RESPREAD); "
                                                                       "re-spread; router layer adjustment"],
    ["rtl/chip/sky130/collect_results.py, wl.tcl", "results → docs/pnr_results.json; per-net wirelength dump"],
    ["rtl/chip/sky130/out/", "netlist, synthesis stats, final GDS/DEF/reports (pnr/); h366k/ = archived 366k "
                             "netlist and reports"],
    ["docs/make_docs_pdf.py → docs.pdf", "this document"],
]

if __name__ == "__main__":
    build()
    print("wrote", os.path.join(ROOT, "docs.pdf"))
