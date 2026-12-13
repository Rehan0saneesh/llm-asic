#!/usr/bin/env python3
"""
Performance / area model for two model-on-silicon (MoS) ASICs. No external DRAM/HBM:
weights are hardwired (mask ROM + constant MACs, Taalas HC1 / ChatJimmy style) and the KV cache
lives in on-die SRAM distributed next to attention units.

  MOS-1M : big chip. Holds a full 1M-token KV cache on-die. Size is ignored (multi-reticle / wafer-scale).
  MOS-C  : small chip. Fixed on-die KV budget + a hardware Compaction Engine so one session can keep
           running indefinitely in the same context (evict / merge / self-summarize).

Pure standard library.  Every constant tagged EST is an estimate to be replaced by measured data.

Usage:
  python3 perf_model.py big                       # 1M-context chip: speed, prefill, area
  python3 perf_model.py small                     # compacting chip: area + session simulation
  python3 perf_model.py small --session 2000000 --budget 16384
  python3 perf_model.py scale                     # 32B-class @1M ctx sized for 15k tok/s (MOS-32B-1M study)
  python3 perf_model.py scale --model dense32b --kv-bits 3 --target-tok-s 20000
  python3 perf_model.py all
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace

RETICLE_MM2 = 858.0  # max single-die size (26 x 33 mm)


# =========================================================================== models
@dataclass(frozen=True)
class ModelCfg:
    name: str
    params: float
    layers: int
    q_heads: int
    kv_heads: int
    head_dim: int
    native_ctx: int          # context the model was trained for
    global_every: int = 1    # 1 = all layers global; 6 = 5 local : 1 global
    window: int = 0          # sliding window for local layers (0 + global_every>1 = linear-attention layers, no KV)
    linear_state_elems: int = 0  # per linear-attention (e.g. Gated DeltaNet) layer: constant recurrent state size
    active_params: float = 0     # MoE: params used per token (0 = dense, all params active)
    attn_layers: int = 0         # explicit count of softmax-attention layers (0 = derive from global_every)
    linear_layers: int = 0       # explicit count of recurrent-state layers (0 = all non-attention layers)

    @property
    def active(self) -> float:
        return self.active_params or self.params

    @property
    def n_global(self) -> int:
        if self.attn_layers:
            return self.attn_layers
        return self.layers if self.global_every == 1 else self.layers // self.global_every

    @property
    def n_local(self) -> int:
        return self.layers - self.n_global

    @property
    def gqa(self) -> int:
        return self.q_heads // self.kv_heads

    @property
    def kv_elems_per_tok_layer(self) -> int:
        return 2 * self.kv_heads * self.head_dim

    def kv_elems_resident(self, ctx: int) -> int:
        """KV elements stored for a context of `ctx` tokens (= elements read per decoded token)."""
        local = min(ctx, self.window) if self.window else 0
        return self.kv_elems_per_tok_layer * (self.n_global * ctx + self.n_local * local)


MODELS = {
    # real, open, trained to 1M context (dual-chunk attention). Best candidate for MOS-1M.
    "qwen7b_1m": ModelCfg("Qwen2.5-7B-Instruct-1M", 7.6e9, 28, 28, 4, 128, 1_010_000),
    # what HC1 hardwires; only trained to 128k -> would need long-context fine-tune for 1M.
    "llama8b": ModelCfg("Llama-3.1-8B", 8.03e9, 32, 32, 8, 128, 131_072),
    # hypothetical co-designed model: 5 local (4k window) : 1 global. Needs training.
    "hybrid8b": ModelCfg("8B hybrid 5:1 (hypothetical)", 8.0e9, 32, 32, 8, 128, 1_048_576, 6, 4096),
    # small-chip candidates
    "llama3b": ModelCfg("Llama-3.2-3B", 3.21e9, 28, 24, 8, 128, 131_072),
    "llama1b": ModelCfg("Llama-3.2-1B", 1.24e9, 16, 32, 8, 64, 131_072),
    # ---- 32B-class (MOS-32B-1M study, docs/MOS-32B-1M.md)
    # Qwen3.5-27B: 64 layers = 16 x (3 Gated-DeltaNet + 1 gated softmax attention); attn 24 q / 4 kv heads, dim 256.
    # Documented native ctx 262k (1M NOT confirmed). DeltaNet state size is an EST (48 heads x 128 x 128).
    "qwen35_27b": ModelCfg("Qwen3.5-27B (hybrid, 262k native)", 27e9, 64, 24, 4, 256, 262_144, 4, 0, 48 * 128 * 128),
    # hypothetical co-designed 32B with the same hybrid shape, trained/extended to 1M
    "mos32b_hybrid": ModelCfg("32B hybrid 3:1 DeltaNet:attn (hypothetical, 1M)", 32e9, 64, 24, 4, 256, 1_048_576,
                              4, 0, 48 * 128 * 128),
    # dense Qwen3-32B-like: every layer is softmax attention (64 q / 8 kv heads, dim 128); 128k with YaRN
    "dense32b": ModelCfg("Dense 32B (Qwen3-32B-like)", 32.8e9, 64, 64, 8, 128, 131_072),
    # ---- "best fit" candidates: hybrid + MoE, ~30-35B stored, ~3B active
    # NVIDIA Nemotron 3 Nano 30B-A3B: 52 layers = 23 Mamba-2 + 23 MoE + 6 GQA attention (32 q / 2 kv, dim 128).
    # Trained for up to 1M ctx. Values from the real config.json: 31,577,937,344 params, pattern
    # MEMEM*EMEMEM*E..., Mamba-2 64 heads x 64 dim x 128 state, 128 experts (top-6) + 1 shared, d_model 2688.
    "nemotron3_nano": ModelCfg("Nemotron 3 Nano 30B-A3B (Mamba-2 hybrid MoE, 1M)", 31_577_937_344, 52, 32, 2, 128,
                               1_048_576, 1, 0, 64 * 64 * 128, 3.6e9, 6, 23),
    # Qwen3.5-35B-A3B: 40 layers = 10 x (3 Gated-DeltaNet + 1 gated attention), all MoE; attn 16 q / 2 kv, dim 256.
    # 262k native, model card says extensible to ~1M with YaRN. DeltaNet state is an EST (32 heads x 128 x 128).
    "qwen35_35b_a3b": ModelCfg("Qwen3.5-35B-A3B (DeltaNet hybrid MoE, 262k->1M YaRN)", 35e9, 40, 16, 2, 256,
                               262_144, 4, 0, 32 * 128 * 128, 3e9),
}


# =========================================================================== chips
@dataclass(frozen=True)
class ChipCfg:
    name: str
    kv_tokens: int                  # on-die KV capacity per session (tokens)
    sessions: int = 1               # concurrent sessions with full KV resident
    weight_bits: float = 4.0
    kv_bits: float = 4.0            # INT4 KV w/ per-block scales
    clock_hz: float = 1.0e9
    attn_macs: int = 8_000_000      # attention MAC units, distributed beside SRAM banks
    pipeline_tok_s: float = 17_000  # EST/calibrated: HC1 single-user decode at short ctx
    prefill_tok_s: float = 200_000  # EST: weight-pipeline prompt ingestion rate (tokens streamed back-to-back)
    # area (TSMC N6-class) ------------------------------------------------------------
    rom_mbit_mm2: float = 34.0      # calibrated: ~8B x ~3.5b in 815 mm² (HC1), incl. MACs
    sram_mbit_mm2: float = 25.0     # EST: N6 HD SRAM macro density incl. periphery
    attn_mac_um2: float = 150.0     # EST: INT4xFP8 MAC + FP accumulate + share of softmax
    misc_mm2: float = 60.0          # EST: PCIe, control, scratch activations, I/O
    # SRAM bank bandwidth ------------------------------------------------------------
    macro_kbit: int = 512
    macro_port_bits: int = 128

    def sram_bytes(self, m: ModelCfg) -> float:
        return m.kv_elems_resident(self.kv_tokens) * self.kv_bits / 8 * self.sessions

    def sram_bw(self, m: ModelCfg) -> float:
        macros = self.sram_bytes(m) * 8 / (self.macro_kbit * 1024)
        return macros * self.macro_port_bits / 8 * self.clock_hz


CHIPS = {
    "big": ChipCfg("MOS-1M (1M ctx on-die)", kv_tokens=1_048_576, attn_macs=8_000_000),
    "small": ChipCfg("MOS-C (32k on-die + compaction)", kv_tokens=32_768, attn_macs=512_000),
}


# =========================================================================== physics
def area(m: ModelCfg, c: ChipCfg) -> dict[str, float]:
    a = {
        "weights ROM+MAC": m.params * c.weight_bits / 1e6 / c.rom_mbit_mm2,
        "KV SRAM": c.sram_bytes(m) * 8 / 1e6 / c.sram_mbit_mm2,
        "attention units": c.attn_macs * c.attn_mac_um2 / 1e6,
        "misc / IO": c.misc_mm2,
    }
    a["TOTAL"] = sum(a.values())
    return a


def t_decode(m: ModelCfg, c: ChipCfg, ctx: int) -> tuple[float, str]:
    """Seconds to generate one token for one user with `ctx` tokens of history resident."""
    elems = m.kv_elems_resident(ctx)
    t_pipe = 1 / c.pipeline_tok_s
    t_mac = elems * m.gqa / (c.attn_macs * c.clock_hz)
    t_bw = elems * c.kv_bits / 8 / c.sram_bw(m)
    t_attn = max(t_mac, t_bw)
    bott = "weights pipeline" if t_pipe >= t_attn else ("attn MACs" if t_mac >= t_bw else "SRAM bandwidth")
    return t_pipe + t_attn, bott


def t_prefill(m: ModelCfg, c: ChipCfg, n: int, start_ctx: int = 0) -> float:
    """Seconds to ingest n prompt tokens on top of start_ctx tokens already resident."""
    # attention work: sum_{t=start..start+n} elems(t) * gqa  (closed form for linear-in-ctx part)
    e = m.kv_elems_per_tok_layer
    a, b = start_ctx, start_ctx + n
    glob = e * m.n_global * (b * b - a * a) / 2
    loc = e * m.n_local * n * (m.window if m.window else 0)  # upper bound
    macs = (glob + loc) * m.gqa
    return n / c.prefill_tok_s + macs / (c.attn_macs * c.clock_hz)


# =========================================================================== compaction (MOS-C)
@dataclass
class SessionResult:
    method: str
    compactions: int
    total_s: float
    overhead_s: float
    avg_tok_s: float
    avg_ctx: float
    raw_tokens: int


def simulate(m: ModelCfg, c: ChipCfg, session: int, method: str, prompt_frac: float = 0.5,
             keep_frac: float = 0.5, summary_tokens: int = 2048, recent_keep: int = 4096,
             summarize_every: int = 4, chunk: int = 256) -> SessionResult:
    """
    Run a chat session of `session` raw tokens (prompt_frac of them user input = prefill, rest generated)
    through a chip with a fixed KV budget. When KV is full, the Compaction Engine fires:
      evict     : keep sinks + heavy-hitters (accumulated attention score) + recent -> keep_frac of budget.
                  Scores come free from the attention units; cost = one SRAM compaction sweep.
      merge     : same budget outcome, but low-score neighbours are averaged instead of dropped
                  (one extra read per merged pair).
      summarize : model writes a `summary_tokens` summary of the old context, KV is reset to
                  [summary + last recent_keep tokens], which are re-prefilled.
      hybrid    : evict normally; every `summarize_every`-th compaction is a summarize.
    Answer quality CANNOT be modelled here — that's what Stage 1 (needle / RULER tests) measures.
    """
    budget = c.kv_tokens
    ctx = 0
    total = overhead = ctx_acc = 0.0
    n_comp = 0
    done = 0
    sweep = lambda: c.sram_bytes(m) * 2 / c.sram_bw(m)  # read+write the whole KV array

    while done < session:
        step = min(chunk, session - done, budget - ctx)
        if step <= 0:  # ---- compaction
            n_comp += 1
            mode = method
            if method == "hybrid":
                mode = "summarize" if n_comp % summarize_every == 0 else "evict"
            if mode in ("evict", "merge"):
                cost = sweep() * (1.5 if mode == "merge" else 1.0)
                ctx = int(budget * keep_frac)
            elif mode == "summarize":
                cost = summary_tokens * t_decode(m, c, ctx)[0]          # write the summary
                ctx = min(summary_tokens + recent_keep, budget // 2)
                cost += t_prefill(m, c, ctx)                              # re-ingest summary + recent
            else:
                raise ValueError(method)
            overhead += cost
            total += cost
            continue
        n_prompt = int(step * prompt_frac)
        n_gen = step - n_prompt
        total += t_prefill(m, c, n_prompt, ctx)
        total += n_gen * t_decode(m, c, ctx + n_prompt + n_gen // 2)[0]
        ctx += step
        done += step
        ctx_acc += ctx * step
    gen_tokens = session * (1 - prompt_frac)
    return SessionResult(method, n_comp, total, overhead, gen_tokens / total, ctx_acc / session, session)


# =========================================================================== scale-up solver (MOS-32B-1M)
# HC1 calibration: Llama-3.1-8B (32 layers) at ~17k tok/s single-user => ~1.84 us per layer through the weight
# pipeline, with ~1.36e14 weight MAC/s delivered to one user.
HC1_LAYER_S = 1 / 17_000 / 32
HC1_USER_MAC_S = 8.03e9 * 17_000


@dataclass(frozen=True)
class ScaleCfg:
    """Size a no-external-memory MoS chip to hit `target_tok_s` per user at context `ctx`. All EST unless noted."""
    target_tok_s: float = 15_000
    ctx: int = 1_048_576
    attn_frac: float = 0.5          # share of the per-token latency budget given to attention
    clock_hz: float = 1.0e9         # N3-class
    node_speed_gain: float = 1.3    # N6 -> N3 logic speed at iso-power (EST, published foundry claims)
    weight_bits: float = 4.0
    kv_bits: float = 4.0
    state_bytes: float = 2.0        # DeltaNet recurrent state precision (BF16)
    rom_mbit_mm2_lo: float = 34.0   # calibrated: HC1 (8B ~3.5b in 815 mm² N6, incl. MACs)
    rom_mbit_mm2_hi: float = 100.0  # EST: Taalas next gen "~20B params per chip" in FP4
    sram_mbit_mm2: float = 30.0     # N3 HD SRAM macro incl. periphery (bitcell-level ~31.8-33.5; N2 ~38)
    attn_mac_um2: float = 30.0      # N3 INT4(K/V) x INT8(Q) MAC + accumulate share
    misc_mm2: float = 400.0         # DeltaNet units, softmax/norm, sampler, UCIe, PCIe, control
    die_mm2: float = 800.0          # usable per reticle-class die
    # energy (EST, N3-class, on-die short wires)
    e_weight_mac_pj: float = 0.05   # hardwired ROM-MAC
    e_attn_mac_pj: float = 0.20
    e_sram_bit_pj: float = 0.03
    sram_leak_w_per_gb: float = 20.0
    # cost (public estimates, 2026)
    wafer_usd: float = 20_000       # TSMC N3 (~$17-22k)
    mask_set_usd: float = 15e6      # full N3 mask set per unique base design
    metal_masks_usd: float = 1.5e6  # per-model metal-only customisation per weight die (EST)
    d0_per_cm2: float = 0.10        # defect density
    package_usd: float = 8_000      # CoWoS-L-class multi-die assembly + test per unit (EST)


def dies_per_wafer(area_mm2: float, wafer_d_mm: float = 300.0) -> int:
    import math
    return int(math.pi * (wafer_d_mm / 2) ** 2 / area_mm2 - math.pi * wafer_d_mm / math.sqrt(2 * area_mm2))


def solve_scale(m: ModelCfg, s: ScaleCfg) -> dict:
    import math
    t_tok = 1 / s.target_tok_s
    t_attn = s.attn_frac * t_tok
    t_layer = (1 - s.attn_frac) * t_tok / m.layers
    kv_elems = m.kv_elems_resident(s.ctx)
    attn_macs_tok = kv_elems * m.gqa                       # MACs per decoded token (QK + PV)
    fabric_macs = attn_macs_tok / (t_attn * s.clock_hz)    # SHARED fabric: whole array serves the active layer
    per_layer_macs = fabric_macs * m.n_global              # if every attention layer had its own units
    kv_bytes = kv_elems * s.kv_bits / 8
    state_bytes = (m.linear_layers or m.n_local) * m.linear_state_elems * s.state_bytes if m.window == 0 else 0.0
    sram_bytes = kv_bytes + state_bytes
    macros = sram_bytes * 8 / (512 * 1024)
    sram_bw = macros * 16 * s.clock_hz                     # 128-bit port per 512-kbit macro
    bw_need = kv_bytes / t_attn
    rom_bits = m.params * s.weight_bits
    weight_rate = m.active / ((1 - s.attn_frac) * t_tok)   # MAC/s delivered while the token is in the weight tiles
    area = {
        "weights (ROM+MAC) @HC1 density": rom_bits / 1e6 / s.rom_mbit_mm2_lo,
        "weights (ROM+MAC) @next-gen density": rom_bits / 1e6 / s.rom_mbit_mm2_hi,
        "KV + state SRAM": sram_bytes * 8 / 1e6 / s.sram_mbit_mm2,
        "attention fabric (shared)": fabric_macs * s.attn_mac_um2 / 1e6,
        "misc": s.misc_mm2,
    }
    common = area["KV + state SRAM"] + area["attention fabric (shared)"] + area["misc"]
    tot_lo = area["weights (ROM+MAC) @next-gen density"] + common
    tot_hi = area["weights (ROM+MAC) @HC1 density"] + common
    # prefill: weight pipeline accepts one token per layer-time; attention is quadratic
    e = m.kv_elems_per_tok_layer
    pre_attn_macs = (e * m.n_global * s.ctx * s.ctx / 2 + e * m.n_local * s.ctx * (m.window or 0)) * m.gqa
    prefill_s = s.ctx * t_layer + pre_attn_macs / (fabric_macs * s.clock_hz)
    # power for ONE user at target speed (batching more users multiplies the dynamic part)
    p = {
        "weight MACs": m.active * s.target_tok_s * s.e_weight_mac_pj * 1e-12,
        "attention MACs": attn_macs_tok * s.target_tok_s * s.e_attn_mac_pj * 1e-12,
        "SRAM reads": kv_bytes * 8 * s.target_tok_s * s.e_sram_bit_pj * 1e-12,
        "SRAM leakage": sram_bytes / 1e9 * s.sram_leak_w_per_gb,
    }
    # cost
    w_dies_lo = math.ceil(area["weights (ROM+MAC) @next-gen density"] / s.die_mm2)
    w_dies_hi = math.ceil(area["weights (ROM+MAC) @HC1 density"] / s.die_mm2)
    m_dies = math.ceil(common / s.die_mm2)
    dpw = dies_per_wafer(s.die_mm2)
    y = math.exp(-s.die_mm2 / 100 * s.d0_per_cm2)
    die_usd = s.wafer_usd / (dpw * y)
    cost = {
        "dies per wafer": dpw, "die yield": y, "USD per good die": die_usd,
        "dies (weights lo-hi)": (w_dies_lo, w_dies_hi), "dies (SRAM/attention)": m_dies,
        "unit silicon USD (lo-hi)": ((w_dies_lo + m_dies) * die_usd, (w_dies_hi + m_dies) * die_usd),
        "unit incl. package USD (lo-hi)": ((w_dies_lo + m_dies) * die_usd + s.package_usd,
                                           (w_dies_hi + m_dies) * die_usd + s.package_usd),
        "masks USD (lo-hi)": (2 * s.mask_set_usd + w_dies_lo * s.metal_masks_usd,
                              2 * s.mask_set_usd + w_dies_hi * s.metal_masks_usd),
    }
    return dict(model=m, cfg=s, t_layer=t_layer, kv_bytes=kv_bytes, state_bytes=state_bytes, sram_bytes=sram_bytes,
                attn_macs_tok=attn_macs_tok, fabric_macs=fabric_macs, per_layer_macs=per_layer_macs,
                sram_bw=sram_bw, bw_need=bw_need, weight_rate=weight_rate,
                weight_rate_vs_hc1=weight_rate / HC1_USER_MAC_S,
                layer_speedup_vs_hc1=HC1_LAYER_S / t_layer, area=area, total_lo=tot_lo, total_hi=tot_hi,
                prefill_s=prefill_s, power=p, cost=cost)


# =========================================================================== reports
def fmt_ctx(n: int) -> str:
    return f"{n // 1_048_576}M" if n >= 1_048_576 else f"{n // 1024}k"


def fmt_t(s: float) -> str:
    return f"{s * 1e3:.0f} ms" if s < 1 else (f"{s:.1f} s" if s < 120 else f"{s / 60:.1f} min")


def area_report(m: ModelCfg, c: ChipCfg) -> str:
    a = area(m, c)
    lines = [f"  area (N6-class):"]
    for k, v in a.items():
        lines.append(f"    {k:<18}{v:>9,.0f} mm²")
    lines.append(f"    -> {a['TOTAL'] / RETICLE_MM2:.1f} reticle-sized dies "
                 f"({'fits one die' if a['TOTAL'] <= RETICLE_MM2 else 'chiplets / wafer-scale'})")
    lines.append(f"  KV SRAM: {c.sram_bytes(m) / 1e9:.2f} GB, bank bandwidth {c.sram_bw(m) / 1e15:.2f} PB/s")
    return "\n".join(lines)


def report_big(m: ModelCfg, c: ChipCfg) -> str:
    out = [f"\n=== {c.name}  |  {m.name}  (trained ctx {fmt_ctx(m.native_ctx)})"]
    if m.native_ctx < 0.95 * c.kv_tokens:
        out.append(f"  ! model trained only to {fmt_ctx(m.native_ctx)}: needs long-context fine-tune before hardwiring")
    out.append(area_report(m, c))
    out.append(f"\n  {'ctx':>6} {'decode tok/s':>13} {'prefill (from 0)':>17}  bottleneck")
    for ctx in [4_096, 32_768, 131_072, 262_144, 524_288, 1_048_576]:
        t, b = t_decode(m, c, ctx)
        out.append(f"  {fmt_ctx(ctx):>6} {1 / t:>13,.0f} {fmt_t(t_prefill(m, c, ctx)):>17}  {b}")
    return "\n".join(out)


def report_small(m: ModelCfg, c: ChipCfg, session: int) -> str:
    out = [f"\n=== {c.name}  |  {m.name}  |  KV budget {fmt_ctx(c.kv_tokens)}",
           area_report(m, c),
           f"\n  session of {session:,} raw tokens (50% prompt / 50% generated):",
           f"  {'method':<10} {'compactions':>11} {'overhead':>10} {'total':>10} {'avg gen tok/s':>14} {'avg resident ctx':>17}"]
    for meth in ["evict", "merge", "summarize", "hybrid"]:
        r = simulate(m, c, session, meth)
        out.append(f"  {meth:<10} {r.compactions:>11,} {fmt_t(r.overhead_s):>10} {fmt_t(r.total_s):>10} "
                   f"{r.avg_tok_s:>14,.0f} {fmt_ctx(int(r.avg_ctx)) if r.avg_ctx >= 1024 else int(r.avg_ctx):>17}")
    return "\n".join(out)


def report_scale(r: dict) -> str:
    m, s, a, c, pw = r["model"], r["cfg"], r["area"], r["cost"], r["power"]
    usd = lambda x: f"${x / 1e6:,.0f}M" if x >= 1e6 else f"${x:,.0f}"
    out = [f"\n=== SCALE: {m.name}  |  target {s.target_tok_s:,.0f} tok/s/user @ {fmt_ctx(s.ctx)} ctx  "
           f"(trained ctx {fmt_ctx(m.native_ctx)})"]
    if m.native_ctx < 0.95 * s.ctx:
        out.append(f"  ! model documented only to {fmt_ctx(m.native_ctx)}: needs context extension + validation first")
    out += [
        f"  KV cache @ctx       : {r['kv_bytes'] / 1e9:,.1f} GB  (+ {r['state_bytes'] / 1e6:,.0f} MB linear-attn state)",
        f"  MACs per token      : weights {m.active / 1e9:,.1f} G active of {m.params / 1e9:,.1f} G stored | "
        f"attention {r['attn_macs_tok'] / 1e9:,.0f} G ({r['attn_macs_tok'] / m.active:.1f}x weights)",
        f"  latency budget      : {1e6 / s.target_tok_s:.1f} us/token = {s.attn_frac:.0%} attention + "
        f"{m.layers} layers x {r['t_layer'] * 1e9:,.0f} ns",
        f"  weight pipeline     : {r['layer_speedup_vs_hc1']:.1f}x faster per layer than HC1, "
        f"{r['weight_rate'] / 1e12:,.0f} TMAC/s to one user ({r['weight_rate_vs_hc1']:.1f}x HC1)",
        f"  attention fabric    : {r['fabric_macs'] / 1e6:,.1f} M MACs shared "
        f"(vs {r['per_layer_macs'] / 1e6:,.0f} M if per-layer)",
        f"  KV bandwidth        : need {r['bw_need'] / 1e12:,.0f} TB/s, banked SRAM gives {r['sram_bw'] / 1e15:,.1f} PB/s "
        f"({'OK' if r['sram_bw'] >= r['bw_need'] else 'SHORT'})",
        f"  prefill {fmt_ctx(s.ctx):>4} prompt  : {fmt_t(r['prefill_s'])}",
        "  area (N3-class):"]
    for k, v in a.items():
        out.append(f"    {k:<38}{v:>9,.0f} mm²")
    out.append(f"    {'TOTAL':<38}{r['total_lo']:>9,.0f} - {r['total_hi']:,.0f} mm²  "
               f"(~{r['total_lo'] / RETICLE_MM2:.0f}-{r['total_hi'] / RETICLE_MM2:.0f} reticles)")
    out.append(f"  power, 1 user @ target: " + ", ".join(f"{k} {v:,.0f} W" for k, v in pw.items())
               + f"  => ~{sum(pw.values()):,.0f} W")
    out.append(f"  cost: {c['dies per wafer']} dies/wafer, yield {c['die yield']:.0%}, {usd(c['USD per good die'])}/good die; "
               f"dies = {c['dies (weights lo-hi)'][0]}-{c['dies (weights lo-hi)'][1]} weight + "
               f"{c['dies (SRAM/attention)']} SRAM/attn")
    out.append(f"        unit ~{usd(c['unit incl. package USD (lo-hi)'][0])}-{usd(c['unit incl. package USD (lo-hi)'][1])} "
               f"incl. package; masks ~{usd(c['masks USD (lo-hi)'][0])}-{usd(c['masks USD (lo-hi)'][1])}")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("which", choices=["big", "small", "scale", "all"], nargs="?", default="all")
    ap.add_argument("--model", choices=MODELS, nargs="*")
    ap.add_argument("--kv-bits", type=float)
    ap.add_argument("--budget", type=int, help="MOS-C KV budget in tokens")
    ap.add_argument("--macs", type=int, help="attention MAC count")
    ap.add_argument("--session", type=int, default=1_000_000, help="MOS-C session length (raw tokens)")
    ap.add_argument("--target-tok-s", type=float, default=15_000, help="scale: per-user decode target")
    ap.add_argument("--ctx", type=int, default=1_048_576, help="scale: context length")
    ap.add_argument("--attn-frac", type=float, default=0.5, help="scale: share of latency budget for attention")
    a = ap.parse_args()

    def tweak(c: ChipCfg) -> ChipCfg:
        if a.kv_bits:
            c = replace(c, kv_bits=a.kv_bits)
        if a.macs:
            c = replace(c, attn_macs=a.macs)
        return c

    if a.which in ("big", "all"):
        for mk in a.model or ["qwen7b_1m", "hybrid8b", "llama8b"]:
            print(report_big(MODELS[mk], tweak(CHIPS["big"])))
    if a.which in ("small", "all"):
        c = tweak(CHIPS["small"])
        if a.budget:
            c = replace(c, kv_tokens=a.budget)
        for mk in a.model or ["llama3b", "llama1b"]:
            print(report_small(MODELS[mk], c, a.session))
    if a.which in ("scale", "all"):
        sc = ScaleCfg(target_tok_s=a.target_tok_s, ctx=a.ctx, attn_frac=a.attn_frac)
        if a.kv_bits:
            sc = replace(sc, kv_bits=a.kv_bits)
        for mk in a.model or ["mos32b_hybrid", "qwen35_27b", "dense32b"]:
            print(report_scale(solve_scale(MODELS[mk], sc)))


if __name__ == "__main__":
    main()
