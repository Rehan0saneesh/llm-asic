"""
Floating-point, one-token-at-a-time reference of the NemotronH forward pass, structured exactly like the MoS chip
program (mos/chip/compile_chip.py): every point the chip quantizes is a named *tap*. Running it over calibration text
records each tap's absmax, which fixes every static scale on the chip.

Works for both the HF-trained MOS-NanoH (fused expert tensors, "model." prefix) and the real Nemotron 3 Nano
checkpoint ("backbone." prefix, one tensor per expert) through `Weights`.
Semantics follow transformers' modeling_nemotron_h (cached single-token path): RMSNorm -> mixer -> residual add.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Arch:
    vocab: int
    d: int
    pattern: str                 # e.g. "MEM*E"
    eps: float
    # mamba
    m_heads: int
    m_hdim: int
    m_groups: int
    m_state: int
    conv_k: int
    # attention
    a_heads: int
    a_kv: int
    a_hdim: int
    kv_window: int               # chip KV slots (sliding window); >= context means full attention
    # moe
    n_exp: int
    topk: int
    e_inter: int
    s_inter: int
    routed_scale: float
    norm_topk: bool

    @property
    def d_inner(self):
        return self.m_heads * self.m_hdim

    @property
    def conv_dim(self):
        return self.d_inner + 2 * self.m_groups * self.m_state

    @staticmethod
    def from_hf(cfg, kv_window: int) -> "Arch":
        pat = "".join({"linear_attention": "M", "moe": "E", "full_attention": "*", "mlp": "-",
                       "mamba": "M", "attention": "*"}[t] for t in cfg.layers_block_type)
        return Arch(cfg.vocab_size, cfg.hidden_size, pat, cfg.layer_norm_epsilon,
                    cfg.mamba_num_heads, cfg.mamba_head_dim, cfg.n_groups, cfg.ssm_state_size, cfg.conv_kernel,
                    cfg.num_attention_heads, cfg.num_key_value_heads, cfg.head_dim, kv_window,
                    cfg.n_routed_experts, cfg.num_experts_per_tok, cfg.moe_intermediate_size,
                    cfg.moe_shared_expert_intermediate_size, float(cfg.routed_scaling_factor), bool(cfg.norm_topk_prob))


class Weights:
    """Uniform accessor: W(l, role, e=None) -> float64 numpy array."""

    def __init__(self, get, names):
        self.get, self.names = get, set(names)
        self.pre = "backbone." if any(n.startswith("backbone.") for n in self.names) else "model."
        self._cache = {}

    def _t(self, n):
        if n not in self._cache:
            self._cache[n] = np.asarray(self.get(n), dtype=np.float64)
        return self._cache[n]

    def drop(self):
        self._cache.clear()

    def name(self, l, role, e=None):
        p = f"{self.pre}layers.{l}." if l is not None else self.pre
        if role == "embed":
            return self.pre + "embeddings.weight"
        if role == "norm_f":
            return self.pre + "norm_f.weight"
        if role == "lm_head":
            return "lm_head.weight"
        if role == "norm":
            return p + "norm.weight"
        if role in ("up", "down") and e is not None:
            fused = p + f"mixer.experts.{role}_proj"
            if fused in self.names:
                return (fused, e)
            return p + f"mixer.experts.{e}.{role}_proj.weight"
        m = {"in_proj": "mixer.in_proj.weight", "out_proj": "mixer.out_proj.weight", "conv_w": "mixer.conv1d.weight",
             "conv_b": "mixer.conv1d.bias", "dt_bias": "mixer.dt_bias", "A_log": "mixer.A_log", "D": "mixer.D",
             "gnorm": "mixer.norm.weight", "q": "mixer.q_proj.weight", "k": "mixer.k_proj.weight",
             "v": "mixer.v_proj.weight", "o": "mixer.o_proj.weight", "router": "mixer.gate.weight",
             "cbias": "mixer.gate.e_score_correction_bias", "s_up": "mixer.shared_experts.up_proj.weight",
             "s_down": "mixer.shared_experts.down_proj.weight"}[role]
        return p + m

    def __call__(self, l, role, e=None):
        n = self.name(l, role, e)
        if isinstance(n, tuple):
            return self._t(n[0])[n[1]]
        return self._t(n)


def silu(x):
    return x / (1.0 + np.exp(-x))


def softplus(x):
    return np.where(x > 20, x, np.log1p(np.exp(np.minimum(x, 20))))


@dataclass
class State:
    conv: dict = field(default_factory=dict)      # layer -> [K-1, conv_dim] history (oldest first)
    ssm: dict = field(default_factory=dict)       # layer -> [H, P, N]
    k: dict = field(default_factory=dict)         # layer -> list of [Hkv, hd]
    v: dict = field(default_factory=dict)
    pos: int = 0


class Taps:
    def __init__(self):
        self.amax: dict[str, float] = {}
        self.vals: dict[str, np.ndarray] | None = None   # set to {} to also keep last values (debug)
        self.per_group = True                           # also record per-head / per-group absmax (SSM)

    def __call__(self, name, x):
        a = float(np.abs(x).max()) if np.size(x) else 0.0
        self.amax[name] = max(self.amax.get(name, 0.0), a)
        if self.vals is not None:
            self.vals[name] = np.array(x, dtype=np.float64)
        return x


def rmsnorm(x, g, eps):
    return x / np.sqrt(np.mean(x * x) + eps) * g


def step(A: Arch, W: Weights, st: State, tok: int, tap: Taps | None = None) -> np.ndarray:
    tap = tap or Taps()
    h = tap("resid", W(None, "embed")[tok].copy())
    for l, typ in enumerate(A.pattern):
        tap(f"R{l}", h)                                       # residual entering layer l (per-layer scale)
        x = tap(f"L{l}.xn", rmsnorm(h, W(l, "norm"), A.eps))
        if typ == "M":
            out = _mamba(A, W, st, l, x, tap)
        elif typ == "*":
            out = _attn(A, W, st, l, x, tap)
        elif typ == "E":
            out = _moe(A, W, l, x, tap)
        else:
            raise NotImplementedError(typ)
        h = tap("resid", h + out)
    tap(f"R{len(A.pattern)}", h)
    xf = tap("xf", rmsnorm(h, W(None, "norm_f"), A.eps))
    st.pos += 1
    return tap("logits", W(None, "lm_head") @ xf)


def _mamba(A, W, st, l, x, tap):
    H, P, N, G, di = A.m_heads, A.m_hdim, A.m_state, A.m_groups, A.d_inner
    p = W(l, "in_proj") @ x
    z, xbc, dt = p[:di], p[di:di + A.conv_dim], p[di + A.conv_dim:]
    z = tap(f"L{l}.z", z)
    xbc = np.concatenate([tap(f"L{l}.xbc_x", xbc[:di]), tap(f"L{l}.xbc_bc", xbc[di:])])
    dt = tap(f"L{l}.dt", dt)
    hist = st.conv.get(l, np.zeros((A.conv_k - 1, A.conv_dim)))
    win = np.vstack([hist, xbc[None]])                        # [K, C], current last
    st.conv[l] = win[1:]
    cw = W(l, "conv_w")[:, 0, :]                              # [C, K]
    c = (win.T * cw).sum(axis=1) + W(l, "conv_b")
    c = np.concatenate([tap(f"L{l}.conv_x", c[:di]), tap(f"L{l}.conv_b", c[di:di + G * N]),
                        tap(f"L{l}.conv_c", c[di + G * N:])])
    a = silu(c)
    xs, B, C = tap(f"L{l}.xs", a[:di]), tap(f"L{l}.B", a[di:di + G * N]), tap(f"L{l}.C", a[di + G * N:])
    dtv = softplus(dt + W(l, "dt_bias"))                       # [H]  (time_step_limit is (0, inf))
    Aneg = -np.exp(W(l, "A_log"))
    dA = np.exp(dtv * Aneg)
    tap(f"L{l}.dtv", dtv)
    xs3 = xs.reshape(H, P)
    hpg = H // G
    Bh = np.repeat(B.reshape(G, N), hpg, axis=0)               # [H, N]
    Ch = np.repeat(C.reshape(G, N), hpg, axis=0)
    s = st.ssm.get(l, np.zeros((H, P, N)))
    dx = dtv[:, None] * xs3
    tap(f"L{l}.dx", dx)
    s = s * dA[:, None, None] + dx[:, :, None] * Bh[:, None, :]
    s = tap(f"L{l}.state", s)
    if tap.per_group:
        for hh in range(H):
            tap(f"L{l}.state#h{hh}", s[hh])
    st.ssm[l] = s
    y = (s * Ch[:, None, :]).sum(axis=2) + W(l, "D")[:, None] * xs3
    y = tap(f"L{l}.y", y.reshape(di))
    sz = tap(f"L{l}.silu_z", silu(z))
    gam = W(l, "gnorm")
    tap(f"L{l}.yg", y * gam)                                  # gamma-weighted path (chip: second SSM output)
    tap(f"L{l}.num", y * gam * sz)
    g = tap(f"L{l}.gated", y * sz)
    if tap.per_group:
        for k in range(G):
            tap(f"L{l}.y#g{k}", y.reshape(G, -1)[k]); tap(f"L{l}.gated#g{k}", g.reshape(G, -1)[k])
    gg = g.reshape(G, di // G)
    gn = gg / np.sqrt((gg * gg).mean(axis=1, keepdims=True) + A.eps)
    gn = tap(f"L{l}.gn", gn.reshape(di) * W(l, "gnorm"))
    return W(l, "out_proj") @ gn


def _attn(A, W, st, l, x, tap):
    Hq, Hk, hd, T = A.a_heads, A.a_kv, A.a_hdim, A.kv_window
    q = tap(f"L{l}.q", W(l, "q") @ x).reshape(Hq, hd)
    k = tap(f"L{l}.k", W(l, "k") @ x).reshape(Hk, hd)
    v = tap(f"L{l}.v", W(l, "v") @ x).reshape(Hk, hd)
    ks, vs = st.k.setdefault(l, []), st.v.setdefault(l, [])
    ks.append(k); vs.append(v)
    if len(ks) > T:
        ks.pop(0); vs.pop(0)
    K, V = np.stack(ks), np.stack(vs)                          # [t, Hk, hd]
    o = np.zeros((Hq, hd))
    rep = Hq // Hk
    for h in range(Hq):
        sc = K[:, h // rep, :] @ q[h] / math.sqrt(hd)
        tap(f"L{l}.score_range", sc.max() - sc)
        p = np.exp(sc - sc.max())
        o[h] = (p[:, None] * V[:, h // rep, :]).sum(0) / p.sum()
    o = tap(f"L{l}.o", o.reshape(Hq * hd))
    return W(l, "o") @ o


def _moe(A, W, l, x, tap):
    lg = tap(f"L{l}.rlogit", W(l, "router") @ x)  # (chip: int8 router logits)
    sc = 1.0 / (1.0 + np.exp(-lg))
    choice = sc + W(l, "cbias")
    tap(f"L{l}.cbias", W(l, "cbias"))
    idx = []
    c = choice.copy()
    for _ in range(A.topk):                                   # first-max ties, like the chip
        i = int(np.argmax(c)); idx.append(i); c[i] = -np.inf
    w = sc[idx]
    if A.norm_topk:
        w = w / (w.sum() + 1e-20)
    w = tap(f"L{l}.w", w * A.routed_scale)
    out = np.zeros(A.d)
    for j, e in enumerate(idx):
        u = tap(f"L{l}.e{e}.up", W(l, "up", e) @ x)
        r = tap(f"L{l}.relu2", np.maximum(u, 0) ** 2)
        rw = tap(f"L{l}.rw", r * w[j])
        out += W(l, "down", e) @ rw
    u = tap(f"L{l}.s_up", W(l, "s_up") @ x)
    r = tap(f"L{l}.s_relu2", np.maximum(u, 0) ** 2)
    out += W(l, "s_down") @ r
    return out
