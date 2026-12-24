"""Figures for docs.pdf (make_docs_pdf.py): system / block / dataflow diagrams and charts, one consistent style.

Palette: the dataviz reference palette, light mode. Categorical slots 1-3 (blue, orange, aqua) were run through the
dataviz validator (all checks pass; orange and aqua are below 3:1 contrast on white, so every chart that uses them
labels its marks directly). Diagrams use pale tints of the same hues as fills with the full hue as the edge colour,
so a component type has the same colour in every figure:
  compute units  blue    ·  memory (VMEM / SRAM)  orange    ·  hardwired ROM / constants  aqua
  I/O, host, MCU neutral gray    ·  pipeline register  ink bar
"""
from __future__ import annotations

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle  # noqa: E402

C_BLUE, C_ORANGE, C_AQUA, C_YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
C_INK, C_INK2, C_GRID, C_SURF = "#191919", "#666666", "#e6e6e6", "#ffffff"
C_GOOD, C_WARN = "#008a17", "#c77700"
KIND = {  # fill, edge
    "compute": ("#eaf2fc", C_BLUE),
    "mem": ("#fdece3", C_ORANGE),
    "rom": ("#e1f6f0", "#00a888"),
    "io": ("#f3f3f3", "#8a8a8a"),
    "plain": ("#ffffff", "#8a8a8a"),
    "accent": ("#1b64be", "#1b64be"),
}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8.5, "axes.edgecolor": C_INK2,
                     "axes.labelcolor": C_INK2, "xtick.color": C_INK2, "ytick.color": C_INK2,
                     "axes.spines.top": False, "axes.spines.right": False, "savefig.dpi": 220})


# ------------------------------------------------------------------ drawing helpers
def canvas(w_in, h_in, xmax=100, ymax=None):
    ymax = ymax if ymax is not None else xmax * h_in / w_in
    fig, ax = plt.subplots(figsize=(w_in, h_in))
    ax.set_xlim(0, xmax); ax.set_ylim(0, ymax); ax.axis("off")
    fig.subplots_adjust(0, 0, 1, 1)
    return fig, ax


def box(ax, x, y, w, h, title, sub=None, kind="compute", fs=7.6, sfs=6.4, dashed=False, title_top=False, r=1.2):
    fc, ec = KIND[kind]
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}", facecolor=fc, edgecolor=ec,
                                linewidth=1.1, linestyle="--" if dashed else "-"))
    tc = "white" if kind == "accent" else C_INK
    if title_top:
        ax.text(x + 1.2, y + h - 1.0, title, ha="left", va="top", fontsize=fs, color=tc, fontweight="bold")
        return
    if sub:
        ax.text(x + w / 2, y + h / 2 + 0.45 * fs * 0.32, title, ha="center", va="bottom", fontsize=fs, color=tc,
                fontweight="bold")
        ax.text(x + w / 2, y + h / 2 - 0.2, sub, ha="center", va="top", fontsize=sfs, color=C_INK2 if kind != "accent"
                else "white", linespacing=1.25)
    else:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center", fontsize=fs, color=tc, fontweight="bold")


def arrow(ax, x0, y0, x1, y1, label=None, color=C_INK2, both=False, lw=1.0, lpos=0.5, loff=(0, 1.0), lfs=6.2,
          ls="-", ha="center"):
    ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle="<|-|>" if both else "-|>", mutation_scale=7,
                                 color=color, linewidth=lw, linestyle=ls, shrinkA=0, shrinkB=0))
    if label:
        ax.text(x0 + (x1 - x0) * lpos + loff[0], y0 + (y1 - y0) * lpos + loff[1], label, ha=ha, va="bottom",
                fontsize=lfs, color=C_INK2)


def reg(ax, x, y, h, label=None, dashed=False):
    """pipeline register: a thin ink bar"""
    ax.add_patch(Rectangle((x - 0.45, y), 0.9, h, facecolor=C_INK if not dashed else "white", edgecolor=C_INK,
                           linewidth=0.8, linestyle="--" if dashed else "-"))
    if label:
        ax.text(x, y - 0.8, label, ha="center", va="top", fontsize=5.6, color=C_INK2)


def legend_kinds(ax, x, y, kinds, fs=6.3):
    names = {"compute": "compute unit", "mem": "memory (VMEM / SRAM)", "rom": "hardwired ROM / constants",
             "io": "interface / external", "reg": "pipeline register", "pipe": "register added by PIPE = 1"}
    for k in kinds:
        if k == "reg":
            ax.add_patch(Rectangle((x, y - 0.9), 0.9, 2.2, facecolor=C_INK, edgecolor=C_INK))
        elif k == "pipe":
            ax.add_patch(Rectangle((x, y - 0.9), 0.9, 2.2, facecolor="white", edgecolor=C_INK, linestyle="--",
                                   linewidth=0.8))
        else:
            fc, ec = KIND[k]
            ax.add_patch(Rectangle((x, y - 0.9), 2.6, 2.2, facecolor=fc, edgecolor=ec, linewidth=0.9))
        ax.text(x + 3.4, y + 0.2, names[k], va="center", fontsize=fs, color=C_INK2)
        x += 4.4 + 1.05 * len(names[k])


def save(fig, out, name):
    p = os.path.join(out, name)
    fig.savefig(p, facecolor="white")
    plt.close(fig)
    return p


# ------------------------------------------------------------------ Part I figures
def fig_system(out, tps125=169):
    """Host PC -> USB-C -> RP2040 bridge -> MOS-NanoH chip."""
    fig, ax = canvas(6.9, 2.75)
    ymax = ax.get_ylim()[1]
    # host
    box(ax, 1, 8, 22, 23, "Host computer", kind="io", title_top=True)
    box(ax, 3, 19, 18, 7, "mos_host.py / your app", "text ⇄ token ids", kind="plain", fs=6.6, sfs=5.8)
    box(ax, 3, 10.5, 18, 7, "USB CDC serial port", "/dev/ttyACM0 · COMx", kind="plain", fs=6.6, sfs=5.8)
    # module
    box(ax, 33, 3, 66, 33, "MOS-NanoH USB-C module (reference design)", kind="plain", dashed=True, title_top=True)
    box(ax, 36, 8, 17, 23, "RP2040", "USB 1.1 device\nprotocol bridge\n(firmware/rp2040)\nchip clock out", kind="io",
        fs=7.4, sfs=6.0)
    box(ax, 75, 8, 22, 23, "MOS-NanoH chip", "SKY130 · Caravel\n98k-parameter LLM\nhardwired in silicon\n"
        f"~{tps125:.0f} tok/s @ 12.5 MHz", kind="accent", fs=7.8, sfs=6.2)
    arrow(ax, 23, 18, 36, 18, both=True, lw=1.4, color=C_INK)
    ax.text(29.5, 20.0, "USB-C", ha="center", fontsize=6.8, color=C_INK, fontweight="bold")
    ax.text(29.5, 13.2, "12 Mb/s\nI · R · T · F · G", ha="center", fontsize=5.8, color=C_INK2)
    arrow(ax, 53, 26, 75, 26, "token 6 b · start · reset", lfs=5.6, loff=(0, 0.6))
    arrow(ax, 53, 20.5, 75, 20.5, "temperature 4 b · mode", lfs=5.6, loff=(0, 0.6))
    arrow(ax, 75, 15, 53, 15, "next token 6 b · busy · done", lfs=5.6, loff=(0, 0.6))
    arrow(ax, 53, 10, 75, 10, "clock 12.5 MHz", lfs=5.6, loff=(0, 0.6), ls="--")
    ax.text(66, 4.2, "power: USB VBUS 5 V → 3.3 V (I/O) and 1.8 V (core) regulators", ha="center", fontsize=5.8,
            color=C_INK2)
    del ymax
    return save(fig, out, "system.png")


def fig_perf(out, corners, clk_tok):
    """Maximum token rate per corner (STA f_max) with the two operating points."""
    fig, ax = plt.subplots(figsize=(6.6, 2.15))
    names = [c["label"] for c in corners]
    tps = [c["fmax"] * 1e6 / clk_tok for c in corners]
    y = list(range(len(corners)))[::-1]
    ax.barh(y, tps, height=0.52, color=C_BLUE, edgecolor="white", linewidth=1.5)
    for yi, c, t in zip(y, corners, tps):
        ax.text(t + 8, yi, f"{t:.0f} tok/s  (f_max {c['fmax']:.1f} MHz)", va="center", fontsize=7.6, color=C_INK)
    for f, lab, ha, dx in ((12.5, f"12.5 MHz default: {12.5e6 / clk_tok:.0f} tok/s", "right", -4),
                           (25, f"25 MHz: {25e6 / clk_tok:.0f} tok/s", "left", 4)):
        x = f * 1e6 / clk_tok
        ax.axvline(x, color=C_INK2, linewidth=0.8, linestyle=(0, (3, 2)))
        ax.text(x + dx, len(corners) - 0.3, lab, fontsize=6.4, color=C_INK2, va="center", ha=ha)
    ax.set_yticks(y, names)
    ax.set_xlim(0, 820)
    ax.set_ylim(-0.6, len(corners) + 0.1)
    ax.set_xlabel(f"Maximum decode rate (tokens/s) = f_max / {clk_tok:,} clocks per token")
    ax.xaxis.grid(True, color=C_GRID, linewidth=0.6); ax.set_axisbelow(True)
    fig.tight_layout()
    return save(fig, out, "perf_corners.png")


def fig_power(out, pw, mhz, measured=None):
    """uniform-activity estimates; measured = (mW, mean activity) from a gate-level simulation, drawn first"""
    acts = sorted(pw, key=float)
    vals = [pw[a] * 1e3 for a in acts]
    labels = [f"uniform: {float(a) * 100:.0f}% of nets toggle / clock" for a in acts]
    cols = [C_BLUE] * len(acts)
    if measured:
        vals, cols = [measured[0]] + vals, [C_ORANGE] + cols
        labels = [f"gate-level sim (mean {measured[1] * 100:.1f}% / clock)"] + labels
    fig, ax = plt.subplots(figsize=(6.6, 0.45 * len(vals) + 0.4))
    y = list(range(len(vals)))[::-1]
    ax.barh(y, vals, height=0.5, color=cols, edgecolor="white", linewidth=1.5)
    for k, (yi, v) in enumerate(zip(y, vals)):
        ax.text(v + 0.5, yi, f"{v:.1f} mW" + ("  (measured activity)" if measured and k == 0 else ""), va="center",
                fontsize=7.6, color=C_INK)
    ax.set_yticks(y, labels)
    ax.set_xlim(0, 40)
    ax.set_xlabel(f"Total chip power at {mhz:.0f} MHz, TT corner, extracted parasitics (mW)")
    ax.xaxis.grid(True, color=C_GRID, linewidth=0.6); ax.set_axisbelow(True)
    fig.tight_layout()
    return save(fig, out, "power.png")


def fig_die(out, die_um, macros, user_um=(2920, 3520)):
    """Mechanical drawing of the user-project macro with dimensions (µm)."""
    W, H = die_um
    UW, UH = user_um
    fig, ax = plt.subplots(figsize=(4.4, 4.9))
    ax.set_aspect("equal"); ax.axis("off")
    ax.add_patch(Rectangle((-(UW - W) / 2, -(UH - H) / 2), UW, UH, fill=False, edgecolor=C_INK2, linewidth=0.8,
                           linestyle=(0, (4, 2))))
    ax.add_patch(Rectangle((0, 0), W, H, facecolor="#eaf2fc", edgecolor=C_BLUE, linewidth=1.2))
    ax.text(W * 0.62, H * 0.55, "standard cells\nsequencer · 6 units ·\nhardwired weight ROM\n(48 banks)",
            ha="center", va="center", fontsize=7.4, color=C_INK, linespacing=1.4)
    for m in macros:
        x0, y0, x1, y1 = m["bbox"]
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor="#fdece3", edgecolor=C_ORANGE, linewidth=1.0))
        ax.text((x0 + x1) / 2, (y0 + y1) / 2, m["label"] + "\n2 KB", ha="center", va="center", fontsize=6.6,
                color=C_INK)
    x0, y0, x1, y1 = macros[0]["bbox"]

    def dim(xa, ya, xb, yb, t, off, vertical=False):
        ax.annotate("", xy=(xb, yb), xytext=(xa, ya), arrowprops=dict(arrowstyle="<->", color=C_INK, lw=0.7,
                                                                      shrinkA=0, shrinkB=0))
        if vertical:
            ax.text(xa + off, (ya + yb) / 2, t, rotation=90, ha="center", va="center", fontsize=7, color=C_INK,
                    bbox=dict(fc="white", ec="none", pad=0.5))
        else:
            ax.text((xa + xb) / 2, ya + off, t, ha="center", va="center", fontsize=7, color=C_INK,
                    bbox=dict(fc="white", ec="none", pad=0.5))
    dim(0, -230, W, -230, f"{W / 1000:.2f} mm", 0)
    dim(-230, 0, -230, H, f"{H / 1000:.2f} mm", 0, vertical=True)
    dim(x0, y1 + 50, x1, y1 + 50, f"{(x1 - x0):.1f} µm", 0)
    dim(x1 + 60, y0, x1 + 60, y1, f"{(y1 - y0):.1f} µm", 0, vertical=True)
    ax.text(W / 2, H + 120, f"Caravel user area {UW / 1000:.2f} × {UH / 1000:.2f} mm (dashed)", ha="center",
            fontsize=6.8, color=C_INK2)
    ax.set_xlim(-420, W + 120); ax.set_ylim(-380, H + 230)
    fig.tight_layout()
    return save(fig, out, "die.png")


PINS = [  # (first, last, name, group)
    (0, 4, "Caravel management (JTAG, SPI flash)", "io"), (5, 6, "management UART RX / TX", "io"),
    (7, 7, "—", None), (8, 13, "TOK_IN[5:0]", "in"), (14, 14, "START (rising edge)", "in"),
    (15, 15, "SEQ_RESET (rising edge)", "in"), (16, 21, "TOK_OUT[5:0]", "out"), (22, 22, "BUSY", "out"),
    (23, 23, "DONE (toggles per token)", "out"), (24, 24, "—", None), (25, 25, "MODE (1 = GPIO interface)", "in"),
    (26, 29, "TEMP[3:0] (sampler builds)", "in"), (30, 37, "—", None)]
RP = {8: "GP0-5", 14: "GP6", 15: "GP7", 25: "GP8", 16: "GP9-14", 22: "GP15", 23: "GP16", 26: "GP17-20"}


def fig_pinout(out):
    """mprj_io strip coloured by function, each group bracketed with a short name and its RP2040 pin."""
    fig, ax = canvas(6.9, 2.1)
    col = {"in": ("#eaf2fc", C_BLUE), "out": ("#fdece3", C_ORANGE), "io": KIND["io"], None: ("#ffffff", "#c8c8c8")}
    short = {0: "MGMT", 5: "UART", 8: "TOK_IN", 14: "START", 15: "RESET", 16: "TOK_OUT", 22: "BUSY", 23: "DONE",
             25: "MODE", 26: "TEMP"}
    xs, cw, y0, ch = 3.5, 2.45, 17, 6.0
    for a, b, name, g in PINS:
        fc, ec = col[g]
        for i in range(a, b + 1):
            ax.add_patch(Rectangle((xs + i * cw, y0), cw, ch, facecolor=fc, edgecolor=ec, linewidth=0.6))
            ax.text(xs + i * cw + cw / 2, y0 + ch / 2, str(i), ha="center", va="center", fontsize=4.9, color=C_INK)
    k = 0
    for a, b, name, g in PINS:
        if g is None:
            continue
        x0, x1 = xs + a * cw + 0.3, xs + (b + 1) * cw - 0.3
        up = k % 2 == 0
        yb = y0 + ch + 1.0 if up else y0 - 1.0
        d = 1.0 if up else -1.0
        ax.plot([x0, x0, x1, x1], [yb, yb + d, yb + d, yb], color=C_INK2, linewidth=0.6)
        rp = RP.get(a)
        lab = short[a] + (f"\nRP2040 {rp}" if rp else "")
        ax.text((x0 + x1) / 2, yb + d * 1.6, lab, ha="center", va="bottom" if up else "top", fontsize=5.6,
                color=C_INK, linespacing=1.1)
        k += 1
    legend = [("in", "input to the chip"), ("out", "output from the chip"), ("io", "Caravel management"),
              (None, "unused (input, pulled down)")]
    lx = 3.5
    for g, t in legend:
        fc, ec = col[g]
        ax.add_patch(Rectangle((lx, 1.2), 2.4, 2.0, facecolor=fc, edgecolor=ec, linewidth=0.7))
        ax.text(lx + 3.2, 2.2, t, va="center", fontsize=6.2, color=C_INK2)
        lx += 5 + 0.95 * len(t)
    return save(fig, out, "pinout.png")


# ------------------------------------------------------------------ Part II figures
def fig_block(out):
    fig, ax = canvas(6.9, 3.9)
    box(ax, 1, 1, 98, 52, "mos_caravel_core: Caravel user project", kind="plain", title_top=True, fs=7)
    box(ax, 3, 30, 15, 17, "Host interface", "Wishbone regs\n0x00-0x10\nGPIO mode\nsynchronisers", kind="io",
        fs=6.8, sfs=5.7)
    box(ax, 21, 3, 76, 45, "mos_chip", kind="plain", title_top=True, fs=7)
    box(ax, 23, 33, 15, 10.5, "Sequencer", "PC · microcode\nROM (61 instr.)", kind="compute", fs=6.8, sfs=5.7)
    units = [("matvec", "8 MAC lanes"), ("vec", "norm · LUT\nargmax"), ("conv", "causal\nk = 4"),
             ("ssm", "Mamba-2\nstate"), ("attn", "softmax\nKV ring"), ("router", "MoE\ntop-2")]
    for i, (u, s) in enumerate(units):
        box(ax, 42 + i * 9.1, 33, 8.4, 10.5, u, s, kind="compute", fs=6.6, sfs=5.0)
    box(ax, 42, 19.5, 54, 10, "Hardwired ROMs (standard-cell logic)",
        "INT4 weights in 48 banks · group scales k · requant M/SH · LUTs · constants", kind="rom", fs=6.8, sfs=5.7)
    box(ax, 23, 5, 15, 24.5, "Clock gate", "mos_icg\nunits step every\n3rd clock\n(VM_SRAM = 2)", kind="io", fs=6.8,
        sfs=5.6)
    box(ax, 42, 5, 54, 11, "VMEM: 3 × 2 KB OpenRAM SRAM",
        "3,786 words · activations · SSM states · conv history · KV cache", kind="mem", fs=6.8, sfs=5.7)
    arrow(ax, 18, 38.5, 23, 38.5)
    arrow(ax, 38, 38.2, 42, 38.2)
    for i in range(6):
        arrow(ax, 46.2 + i * 9.1, 33, 46.2 + i * 9.1, 29.5, both=True)
    ax.plot([40, 40], [16.5, 35.5], color=C_INK2, lw=1.0)
    ax.plot([40, 42], [35.5, 35.5], color=C_INK2, lw=1.0)
    arrow(ax, 40, 10.5, 42, 10.5, both=True)
    ax.plot([40, 40], [10.5, 16.5], color=C_INK2, lw=1.0)
    ax.text(39.2, 23, "read / write", rotation=90, fontsize=5.6, color=C_INK2, ha="center", va="center")
    legend_kinds(ax, 3, 55.5 - 0.3, ["compute", "mem", "rom", "io"])
    ax.set_ylim(0, 58)
    return save(fig, out, "block.png")


def fig_model(out):
    fig, ax = canvas(6.9, 1.85)
    blocks = [("embed", "64 chars\n→ d 64", "rom"), ("Mamba-2", "4 heads × 16\nstate 8", "compute"),
              ("MoE", "4 experts × 32\ntop-2 + shared", "compute"), ("Mamba-2", "4 heads × 16\nstate 8", "compute"),
              ("Attention", "4 q heads, 1 KV\n32-slot window", "compute"),
              ("MoE", "4 experts × 32\ntop-2 + shared", "compute"), ("norm + head", "d 64 → 64\nlogits", "rom"),
              ("argmax /\nsampler", "next\ncharacter", "io")]
    w, gap, x = 10.6, 1.75, 1.0
    for i, (t, s, k) in enumerate(blocks):
        box(ax, x, 6, w, 13, t, s, kind=k, fs=6.6, sfs=5.2)
        if i:
            arrow(ax, x - gap, 12.5, x, 12.5)
        x += w + gap
    ax.text(50, 2.6, "residual stream d_model = 64 (int16) · every block: RMSNorm → mixer → add · 97,280 INT4 "
            "weights", ha="center", fontsize=6.0, color=C_INK2)
    ax.set_ylim(0, 21)
    return save(fig, out, "model.png")


def fig_flow(out, name, stages, regs=(), pipe=(), note=None, h_in=1.35):
    """Left-to-right datapath: stages = [(title, sub, kind)], regs = indices of existing registers after a stage,
    pipe = indices where PIPE = 1 adds a register."""
    fig, ax = canvas(6.9, h_in)
    ymax = ax.get_ylim()[1]
    n = len(stages)
    gap = 2.6
    w = (98 - gap * (n - 1)) / n
    y0, hh = ymax * 0.28, ymax * 0.56
    x = 1.0
    for i, (t, s, k) in enumerate(stages):
        box(ax, x, y0, w, hh, t, s, kind=k, fs=6.5, sfs=5.2)
        if i < n - 1:
            arrow(ax, x + w, y0 + hh / 2, x + w + gap, y0 + hh / 2)
            if i in regs:
                reg(ax, x + w + gap / 2, y0 + hh * 0.2, hh * 0.6)
            if i in pipe:
                reg(ax, x + w + gap / 2, y0 + hh * 0.2, hh * 0.6, dashed=True)
        x += w + gap
    if note:
        ax.text(1, ymax * 0.1, note, fontsize=5.8, color=C_INK2, va="center")
    return save(fig, out, f"flow_{name}.png")


def fig_vmem(out, vmap, total, r8):
    groups = {"SSM states": ["state0", "state2"], "KV cache": ["kv3"], "conv history": ["hist0", "hist2"]}
    used = {g: sum(vmap[k][1] for k in ks) for g, ks in groups.items()}
    act = total - sum(used.values())
    segs = [("activations", act, C_BLUE), ("SSM states", used["SSM states"], C_ORANGE),
            ("conv history", used["conv history"], C_AQUA), ("KV cache", used["KV cache"], C_YELLOW)]
    fig, ax = plt.subplots(figsize=(6.6, 1.45))
    left = 0
    for name, v, c in segs:
        ax.barh(0, v, left=left, height=0.55, color=c, edgecolor="white", linewidth=2)
        ax.text(left + v / 2, 0.47, f"{name}\n{v:,} words", ha="center", va="bottom", fontsize=6.6, color=C_INK)
        left += v
    ax.set_xlim(0, total); ax.set_ylim(-0.5, 1.25)
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.set_xlabel(f"VMEM words (total {total:,}: words 0-{r8 - 1} are 16-bit, the rest 8-bit; 5,066 bytes "
                  "in 3 × 2 KB SRAM)")
    fig.tight_layout()
    return save(fig, out, "vmem.png")


def fig_paths(out, paths, budget):
    """Worst setup paths, delay by segment (stacked, one hue, gaps) against the clock budget."""
    fig, ax = plt.subplots(figsize=(6.6, 1.9))
    shades = ["#1b64be", "#338ced", "#84b9f3", "#338ced", "#1b64be", "#84b9f3"]
    for yi, (name, segs) in enumerate(paths[::-1]):
        left = 0
        for k, (lab, d) in enumerate(segs):
            ax.barh(yi, d, left=left, height=0.52, color=shades[k % len(shades)], edgecolor="white", linewidth=2)
            if d >= 5:
                ax.text(left + d / 2, yi + 0.33, lab, ha="center", va="bottom", fontsize=5.4, color=C_INK)
                ax.text(left + d / 2, yi, f"{d:.0f}", ha="center", va="center", fontsize=6.0,
                        color="white" if k % 3 != 2 else C_INK)
            left += d
        ax.text(left + 1, yi, f"{left:.0f} ns", va="center", fontsize=7, color=C_INK)
    ax.axvline(budget, color=C_INK, linewidth=0.9, linestyle=(0, (3, 2)))
    ax.text(budget + 0.6, len(paths) - 0.35, f"budget at 25 MHz: {budget:.1f} ns", fontsize=6.4, color=C_INK)
    ax.set_yticks(range(len(paths)), [p[0] for p in paths[::-1]])
    ax.set_xlim(0, 82); ax.set_ylim(-0.5, len(paths) - 0.05)
    ax.set_xlabel("Delay after the launching register, SS 100 °C 1.60 V corner (ns)")
    ax.xaxis.grid(True, color=C_GRID, linewidth=0.6); ax.set_axisbelow(True)
    fig.tight_layout()
    return save(fig, out, "paths.png")


def fig_verif(out, levels):
    """Verification ladder: each level checked against the one above."""
    fig, ax = canvas(6.9, 2.6)
    ymax = ax.get_ylim()[1]
    n = len(levels)
    hh = (ymax - 4) / n
    for i, (t, s, ok) in enumerate(levels):
        y = ymax - 2 - (i + 1) * hh + 0.6
        box(ax, 1 + i * 2.2, y, 40 - i * 2.2, hh - 1.2, t, kind="compute" if ok else "plain", fs=6.4, dashed=not ok)
        ax.text(43, y + (hh - 1.2) / 2, s, fontsize=6.0, color=C_INK, va="center")
        mark, mc = ("✓ done", C_GOOD) if ok else ("○ pending", C_WARN)
        ax.text(99, y + (hh - 1.2) / 2, mark, fontsize=6.4, color=mc, va="center", ha="right", fontweight="bold")
    return save(fig, out, "verification.png")


def fig_protocol(out):
    fig, ax = canvas(6.9, 3.25)
    ymax = ax.get_ylim()[1]
    lanes = [("Host (mos_host.py)", 12), ("RP2040 bridge", 50), ("MOS-NanoH chip", 88)]
    for t, x in lanes:
        box(ax, x - 11, ymax - 5.5, 22, 4.5, t, kind="io" if x != 88 else "accent", fs=6.6)
        ax.plot([x, x], [2, ymax - 5.5], color=C_GRID, linewidth=1.2, zorder=0)
    y = ymax - 9
    seq = [(12, 50, "'R'"), (50, 88, "SEQ_RESET pulse"), (88, 50, "BUSY falls (VMEM cleared)"), (50, 12, "'K'"),
           (12, 50, "'T', tq"), (50, 88, "TEMP pins = tq / 4"), (50, 12, "'K'"),
           (12, 50, "'F', token   (each prompt character)"), (50, 88, "TOK_IN, START pulse"),
           (88, 50, "DONE toggles, TOK_OUT"), (50, 12, "next token (1 byte)"),
           (12, 50, "'G', n, token"), (50, 88, "n × (feed output back)"), (50, 12, "n bytes, streamed")]
    for a, b, t in seq:
        arrow(ax, a, y, b, y, color=C_INK if a == 12 or b == 12 else C_BLUE, lw=0.9)
        ax.text((a + b) / 2, y + 0.35, t, ha="center", va="bottom", fontsize=5.5, color=C_INK)
        y -= 2.75
    return save(fig, out, "protocol.png")
