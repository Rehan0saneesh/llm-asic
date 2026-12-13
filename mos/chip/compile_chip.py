"""
Compile a NemotronH model (weights + calibration absmax from mos/chip/fpref.py) into a MoS chip Image
(mos/chip/isa.py): ROM tensors, LUTs, CROM constants, VMEM map and the per-token microcode.

Every scale is static: s = absmax / 127 (int8) or / 32767 (int16), from the calibration taps.
"""
from __future__ import annotations

import math

import numpy as np

from mos.chip import isa
from mos.chip.fpref import Arch, Weights
from mos.numerics import quantize_weights_grouped


def qmul(f: float, mbits: int = 15) -> tuple[int, int]:
    """f ~= M / 2^SH with M in [2^(mbits-1), 2^mbits] when possible; SH in [0, 63]."""
    f = float(f)
    if not np.isfinite(f) or f <= 0:
        return 0, 0
    sh = int(math.floor(mbits - 1 - math.log2(f)))
    sh = min(max(sh, 0), 63)
    m = int(round(f * 2.0 ** sh))
    if m >= (1 << 16):
        raise ValueError(f"multiplier {f} too large for a 16-bit M at SH=0")
    return m, sh


class Alloc:
    def __init__(self):
        self.n16, self.n8, self.map16, self.map8 = 0, 0, {}, {}

    def w16(self, name, n):
        self.map16[name] = (self.n16, n); self.n16 += n
        return self.map16[name][0]

    def w8(self, name, n):
        self.map8[name] = (self.n8, n); self.n8 += n
        return name                                   # resolved after r8 known

    def finish(self):
        r8 = self.n16
        return r8, {k: (r8 + a, n) for k, (a, n) in self.map8.items()}


class Compiler:
    def __init__(self, A: Arch, W: Weights, amax: dict, lanes: int = 8, gs: int = 32, act16: bool = False,
                 resid_per_layer: bool = False):
        self.A, self.W, self.amax, self.L, self.gs, self.act16 = A, W, amax, lanes, gs, act16
        self.rpl = resid_per_layer
        self.img = isa.Image(lanes=lanes, gs=gs, vmem_words=0, r8=0, xw=16 if act16 else 8)
        self.img.luts = isa.fixed_tables()
        self.scales: dict[str, float] = {}
        self.prog: list[tuple] = []            # (op, {field: value or ('a8', name)})
        self.err: dict[str, float] = {}
        self.inst_layer: list[int] = []

    # --- scales -----------------------------------------------------------------------------------------------
    def s8(self, tap):
        s = max(self.amax[tap], 1e-12) / 127.0
        self.scales[tap] = s
        return s

    def sa(self, tap):
        """scale of a vector that feeds a matvec: int16 in act16 mode, else int8"""
        return self.s16(tap) if self.act16 else self.s8(tap)

    def s16(self, tap):
        s = max(self.amax[tap], 1e-12) / 32767.0
        self.scales[tap] = s
        return s

    # --- constant stores --------------------------------------------------------------------------------------
    def crom(self, vals) -> int:
        base = len(self.img.crom)
        for v in vals:
            v = int(v)
            assert -(1 << 31) <= v < (1 << 31), v
            self.img.crom.append(v)
        return base

    def lut(self, fn, in_scale, out_scale, bits=8, unsigned=False) -> int:
        i = np.arange(256)
        x = np.where(i >= 128, i - 256, i) * in_scale
        y = np.round(fn(x) / out_scale)
        lo, hi = (0, 65535) if unsigned else (-(1 << (bits - 1)), (1 << (bits - 1)) - 1)
        y = np.clip(y, lo, hi).astype(np.int64)
        self.img.luts.append(y & 0xFFFF)
        return len(self.img.luts) - 1

    def tensor(self, name, w, s_x, s_y_rows) -> int:
        q, k, s_unit = quantize_weights_grouped(np.asarray(w, dtype=np.float64), self.gs)
        f = s_unit * s_x / np.asarray(s_y_rows, dtype=np.float64)
        ms = [qmul(v) for v in f]
        deq = (q.reshape(q.shape[0], -1, self.gs) * (k[:, :, None] * s_unit[:, None, None])).reshape(q.shape)
        self.err[name] = float(np.sqrt(((deq - w) ** 2).sum() / max((w ** 2).sum(), 1e-30)))
        self.img.tensors.append(isa.Tensor(name, q, k, np.array([m for m, _ in ms], dtype=np.int64),
                                           np.array([s for _, s in ms], dtype=np.int64)))
        return len(self.img.tensors) - 1

    def embed_tensor(self, emb, s_R) -> int:
        q, k, s_unit = quantize_weights_grouped(np.asarray(emb, dtype=np.float64), self.gs)
        ms = [qmul(v) for v in s_unit / s_R]
        self.img.tensors.append(isa.Tensor("embed", q, k, np.array([m for m, _ in ms]), np.array([s for _, s in ms])))
        return len(self.img.tensors) - 1

    def emit(self, op, **f):
        self.prog.append((op, f))
        self.inst_layer.append(getattr(self, "cur_layer", -1))

    def norm_op(self, dst, src, n, group, gamma, s_in, s_out, aux=None, eps_crom=None):
        # per channel {SH[5:0] @ bit 24, G signed 24-bit}: gamma spans ~6 decades on Nemotron, so every channel
        # gets its own shift (G in [2^21, 2^22))
        g = np.asarray(gamma, dtype=np.float64) * math.sqrt(group) / (2 ** 15 * s_out)
        ag = np.maximum(np.abs(g), 1e-30)
        sh = np.clip(np.floor(21 - np.log2(ag)), 0, 63).astype(np.int64)
        G = np.round(g * np.exp2(sh)).astype(np.int64)
        assert (np.abs(G) < (1 << 23)).all()
        words = [int(((s & 0x3F) << 24) | (v & 0xFFFFFF)) for s, v in zip(sh, G)]
        words = [w - (1 << 32) if w >= (1 << 31) else w for w in words]
        eps = min(int(round(group * self.A.eps / s_in ** 2)), (1 << 31) - 1)
        f0 = (isa.F_OW16 if self.act16 else 0) | (isa.F_AUX if aux is not None else 0)
        if eps_crom is not None:
            f0 |= isa.F_GEPS
            eps = eps_crom
        self.emit(isa.NORM, f0=f0, f1=dst, f2=src, f3=aux or 0, f4=n, f5=group, f6=self.crom(words), f8=eps)

    # --- model ------------------------------------------------------------------------------------------------
    def compile(self) -> isa.Image:
        A, W, al = self.A, self.W, Alloc()
        d = A.d
        R = al.w16("resid", d)
        nl = len(A.pattern)
        if self.rpl:      # per-layer residual scale covering the layer's input and output; rescale in between
            sR = [max(self.amax[f"R{l}"], self.amax[f"R{l + 1}"], 1e-12) / 32767.0 for l in range(nl)]
        else:
            sR = [self.s16("resid")] * nl
        for l in range(nl):
            self.scales[f"R{l}"] = sR[l]
        s_R = sR[0]
        wa = al.w16 if self.act16 else al.w8                 # region for matvec-input vectors
        X8 = wa("xn", d)
        has_m, has_a, has_e = "M" in A.pattern, "*" in A.pattern, "E" in A.pattern
        if has_m:
            di, cd, H = A.d_inner, A.conv_dim, A.m_heads
            Y16 = al.w16("y", di); G16 = al.w16("gated", di)
            P8 = wa("proj", di + cd + H); CV8 = wa("conv", cd); S8 = wa("silu", cd)
            SZ8 = wa("sz", di); GN8 = wa("gn", di)
        if has_a:
            Q8 = wa("q", A.a_heads * A.a_hdim); K8 = wa("k", A.a_kv * A.a_hdim)
            V8 = wa("v", A.a_kv * A.a_hdim); O8 = wa("o", A.a_heads * A.a_hdim)
        if has_e:
            RL8 = wa("rlogit", A.n_exp); W8 = wa("w", A.topk)
            mi = max(A.e_inter, A.s_inter)
            U8 = wa("up", mi); RR8 = wa("relu", mi); RW8 = wa("rw", mi)
        LG16 = al.w16("logits", A.vocab)
        state, hist, kv = {}, {}, {}
        for l, t in enumerate(A.pattern):
            if t == "M":
                state[l] = al.w16(f"state{l}", A.m_heads * A.m_hdim * A.m_state)
                hist[l] = wa(f"hist{l}", 3 * A.conv_dim)
            elif t == "*":
                kv[l] = wa(f"kv{l}", 2 * A.kv_window * A.a_kv * A.a_hdim)
        if al.n8 == 0:
            al.w8("pad8", 1)                               # keep the 8-bit VMEM bank non-empty for the RTL
        r8, m8 = al.finish()
        self.img.r8, self.img.vmem_words = r8, r8 + al.n8
        a8 = lambda n: n if isinstance(n, int) else (m8[n][0] if n in m8 else al.map16[n][0])
        self.vmap = {**{k: v for k, v in al.map16.items()}, **m8}

        # embedding: int16 residual directly
        self.emit(isa.EMBED, f1=R, f3=self.embed_tensor(W(None, "embed"), s_R))

        for l, t in enumerate(A.pattern):
            self.cur_layer = l
            if sR[l] != s_R:
                m, sh = qmul(s_R / sR[l])
                self.emit(isa.EWMUL, f0=isa.F_BONE | isa.F_OW16, f1=R, f2=R, f3=R, f4=d, f10=m, f11=sh)
                s_R = sR[l]
            s_xn = self.sa(f"L{l}.xn")
            self.norm_op(a8("xn"), R, d, d, W(l, "norm"), s_R, s_xn)
            if t == "M":
                self._mamba(l, W, a8, Y16, G16, R, s_R, s_xn, state[l], a8(hist[l]))
            elif t == "*":
                self._attn(l, W, a8, R, s_R, s_xn, a8(kv[l]))
            elif t == "E":
                self._moe(l, W, a8, R, s_R, s_xn)
            W.drop()
        self.cur_layer = len(A.pattern)
        s_xf = self.sa("xf")
        self.norm_op(a8("xn"), R, d, d, W(None, "norm_f"), s_R, s_xf)
        s_lg = self.s16("logits")
        tid = self.tensor("lm_head", W(None, "lm_head"), s_xf, np.full(A.vocab, s_lg))
        self.emit(isa.MATVEC, f0=isa.F_OW16, f1=LG16, f2=a8("xn"), f3=tid)
        self.emit(isa.ARGMAX, f2=LG16, f4=A.vocab)
        self.emit(isa.END)
        for op, fl in self.prog:
            row = [op] + [0] * isa.NF
            for kk, v in fl.items():
                row[1 + int(kk[1:])] = int(v)
            self.img.prog.append(row)
        self.img.meta = dict(scales=self.scales, vmap=self.vmap, weight_err=self.err, pattern=A.pattern,
                             inst_layer=self.inst_layer)
        return self.img

    def lut_any(self, fn, s_in, s_out, unsigned=False):
        """int8 mode: 256-entry table indexed by the int8 input. act16 mode: 257-knot interpolated table (2 slots)
        indexed by the top byte of the int16 input (isa.Chip.interp)."""
        if not self.act16:
            return self.lut(fn, s_in, s_out)
        k = np.arange(257)
        y = np.round(fn((k - 128) * 256.0 * s_in) / s_out)
        y = np.clip(y, 0, 65535) if unsigned else np.clip(y, -32768, 32767)
        t = np.concatenate([y, np.full(255, y[-1])]).astype(np.int64) & 0xFFFF
        self.img.luts += [t[:256], t[256:]]
        return len(self.img.luts) - 2

    def _mamba(self, l, W, a8, Y16, G16, R, s_R, s_xn, ST, HI):
        A = self.A
        a16 = self.act16
        F, FI = (isa.F_OW16, isa.F_INTERP) if a16 else (0, 0)
        di, cd, H, P, N, G = A.d_inner, A.conv_dim, A.m_heads, A.m_hdim, A.m_state, A.m_groups
        gN = G * N
        s_z, s_xx, s_bc, s_dt = (self.sa(f"L{l}.{n}") for n in ("z", "xbc_x", "xbc_bc", "dt"))
        rows = np.concatenate([np.full(di, s_z), np.full(di, s_xx), np.full(2 * gN, s_bc), np.full(H, s_dt)])
        P8 = a8("proj")
        tid = self.tensor(f"L{l}.in_proj", W(l, "in_proj"), s_xn, rows)
        self.emit(isa.MATVEC, f0=F, f1=P8, f2=a8("xn"), f3=tid)
        # conv1d (per channel int8 taps) -> pre-activation, then SiLU table per segment
        cw = W(l, "conv_w")[:, 0, :]
        cb = W(l, "conv_b")
        s_in = np.concatenate([np.full(di, s_xx), np.full(2 * gN, s_bc)])
        s_w = np.maximum(np.abs(cw).max(axis=1), 1e-12) / 127.0
        s_w = np.maximum(s_w, np.abs(cb) / (s_in * 2.0 ** 30))          # keep the int32 bias in range
        wq = np.clip(np.round(cw / s_w[:, None]), -127, 127).astype(np.int64)
        bq = np.round(cb / (s_in * s_w)).astype(np.int64)
        so = {n: self.sa(f"L{l}.conv_{n}") for n in "xbc"}
        s_out = np.concatenate([np.full(di, so["x"]), np.full(gN, so["b"]), np.full(gN, so["c"])])
        fm = s_in * s_w / s_out
        words = []
        for c in range(cd):                                             # per channel: taps, bias, {SH, M}
            packed = sum((int(wq[c, t]) & 0xFF) << (8 * t) for t in range(4))
            m, sh = qmul(fm[c])
            words += [packed - (1 << 32) if packed >= (1 << 31) else packed, int(bq[c]), (sh << 16) | m]
        self.emit(isa.CONV, f0=F, f1=a8("conv"), f2=P8 + di, f3=HI, f4=cd, f6=self.crom(words))
        silu = lambda x: x / (1 + np.exp(-x))
        s_xs, s_B, s_C = self.sa(f"L{l}.xs"), self.sa(f"L{l}.B"), self.sa(f"L{l}.C")
        for off, n, si, sout in ((0, di, so["x"], s_xs), (di, gN, so["b"], s_B), (di + gN, gN, so["c"], s_C)):
            self.emit(isa.LUT, f0=FI, f1=a8("silu") + off, f2=a8("conv") + off, f4=n,
                      f9=self.lut_any(silu, si, sout))
        # SSM tables: per-head softplus(dt + bias) and exp(dt * A)
        dtb, Aneg = W(l, "dt_bias"), -np.exp(W(l, "A_log"))
        if a16:
            xi = (np.arange(257) - 128) * 256.0 * s_dt
        else:
            i = np.arange(256)
            xi = np.where(i >= 128, i - 256, i) * s_dt
        z = xi[None, :] + dtb[:, None]
        dtv = np.where(z > 30, z, np.log1p(np.exp(np.minimum(z, 30))))          # [H, knots]
        s_dtv = dtv.max() / 65535.0
        self.scales[f"L{l}.dtv_int"] = s_dtv
        tabs_dt = np.clip(np.round(dtv / s_dtv), 0, 65535).astype(np.int64)
        tabs_dA = np.clip(np.round(np.exp(dtv * Aneg[:, None]) * 65536), 0, 65535).astype(np.int64)
        ldt = len(self.img.luts)
        for tabs in (tabs_dt, tabs_dA):
            for h in range(H):
                if a16:
                    t = np.concatenate([tabs[h], np.full(255, tabs[h][-1])])
                    self.img.luts += [t[:256], t[256:]]
                else:
                    self.img.luts.append(tabs[h])
        ldA = ldt + (2 * H if a16 else H)
        # Per-head SSM state scales and per-group output scales. Both cancel in the grouped RMSNorm, and Nemotron
        # needs them: y spans >1e5 between norm groups, the state likewise between heads (measured: per-layer int16
        # gives 30-65% gated-norm error, per-group 1%).
        hpg = H // G
        s_st_l, s_y_l, s_gt_l = self.s16(f"L{l}.state"), self.s16(f"L{l}.y"), self.s16(f"L{l}.gated")
        pick = lambda name, fb: max(self.amax.get(name, 0.0), 1e-12) / 32767.0 if self.amax.get(name, 0.0) > 0 else fb
        s_st = np.array([pick(f"L{l}.state#h{h}", s_st_l) for h in range(H)])
        s_y = np.array([pick(f"L{l}.y#g{k}", s_y_l) for k in range(G)])
        s_gt = np.array([pick(f"L{l}.gated#g{k}", s_gt_l) for k in range(G)])
        S1 = 16 if a16 else 0                     # pre-shift of dt*x*B (keeps the product inside 63 bits)
        # floor quiet heads' state scale so the input multiplier Mb stays within 16 bits at SH=0
        s_st = np.maximum(s_st, s_dtv * s_xs * s_B * 65536.0 * 2.0 ** S1 / 65535.0)
        D = W(l, "D")
        heads = []
        for h in range(H):
            Mb, SHb = qmul(s_dtv * s_xs * s_B * 65536.0 * 2.0 ** S1 / s_st[h])
            # acc = sum(state*C) * 2^SD + Dq*x : SD puts the D-skip constant at ~15 bits of precision
            dreal = abs(D[h]) * s_xs / (s_st[h] * s_C)
            SD = int(np.clip(math.floor(15 - math.log2(max(dreal, 1e-30))), -24, 16))
            Dq = int(round(D[h] * s_xs * 2.0 ** SD / (s_st[h] * s_C)))
            heads.append([Mb, SHb, SD, Dq])
        cmax = 32767 if a16 else 127
        sdm = max(max(hh[2] for hh in heads), 0)
        acc_bits = math.log2(N * 32768.0 * cmax * 2.0 ** sdm + 2.0 ** 15 * cmax) + 1
        S2 = max(0, int(math.ceil(acc_bits + 16 - 62)))
        words = [S1, S2]
        for h, (Mb, SHb, SD, Dq) in enumerate(heads):
            My, SHy = qmul(s_st[h] * s_C * 2.0 ** S2 / (2.0 ** SD * s_y[h // hpg]))
            words += [Mb, SHb, My, SHy, SD, Dq]
        cbase = self.crom(words)
        S8 = a8("silu")
        self.emit(isa.SSM, f0=FI, f1=Y16, f2=S8, f3=S8 + di, f4=S8 + di + gN, f5=P8 + di + cd, f6=ST, f7=H, f8=P,
                  f9=N, f10=hpg, f11=ldt, f12=ldA, f13=cbase)
        # gate: y * silu(z) -> int16 with one multiplier K for all groups (s_g[k] = s_y[k] * s_sz / K, K chosen so no
        # group overflows) ; grouped RMSNorm (per-group EPS) * gamma ; out_proj accumulates into the residual
        s_sz = self.sa(f"L{l}.silu_z")
        self.emit(isa.LUT, f0=FI, f1=a8("sz"), f2=P8, f4=di, f9=self.lut_any(silu, s_z, s_sz))
        K = float(np.min(s_y * s_sz / s_gt))
        s_g = s_y * s_sz / K
        m, sh = qmul(K)
        self.emit(isa.EWMUL, f0=isa.F_OW16, f1=G16, f2=Y16, f3=a8("sz"), f4=di, f10=m, f11=sh)
        s_gn = self.sa(f"L{l}.gn")
        gsz = di // G
        eps_g = [min(int(round(gsz * self.A.eps / sg ** 2)), (1 << 31) - 1) for sg in s_g]
        self.norm_op(a8("gn"), G16, di, gsz, W(l, "gnorm"), s_g[0], s_gn, eps_crom=self.crom(eps_g))
        tid = self.tensor(f"L{l}.out_proj", W(l, "out_proj"), s_gn, np.full(self.A.d, s_R))
        self.emit(isa.MATVEC, f0=isa.F_ACC, f1=R, f2=a8("gn"), f3=tid)

    def _attn(self, l, W, a8, R, s_R, s_xn, KV):
        A = self.A
        hd = A.a_hdim
        s_q, s_k, s_v = (self.sa(f"L{l}.{n}") for n in "qkv")
        s_o = self.sa(f"L{l}.o")
        for n, s in (("q", s_q), ("k", s_k), ("v", s_v)):
            w = W(l, n)
            tid = self.tensor(f"L{l}.{n}_proj", w, s_xn, np.full(w.shape[0], s))
            self.emit(isa.MATVEC, f0=isa.F_OW16 if self.act16 else 0, f1=a8(n), f2=a8("xn"), f3=tid)
        Ms, SHs = qmul(s_q * s_k / (math.sqrt(hd) * isa.EXP_STEP))
        Mo, SHo = qmul(s_v / (2.0 ** 23 * s_o))
        self.emit(isa.ATTN, f0=isa.F_OW16 if self.act16 else 0, f1=a8("o"), f2=a8("q"), f3=a8("k"), f4=a8("v"), f5=KV, f6=A.a_heads, f7=A.a_kv,
                  f8=hd, f9=A.kv_window, f10=Ms, f11=SHs, f12=Mo, f13=SHo,
                  f14=int(math.log2(A.kv_window)), f15=A.a_heads // A.a_kv)
        assert A.kv_window & (A.kv_window - 1) == 0, "KV window must be a power of two"
        tid = self.tensor(f"L{l}.o_proj", W(l, "o"), s_o, np.full(A.d, s_R))
        self.emit(isa.MATVEC, f0=isa.F_ACC, f1=R, f2=a8("o"), f3=tid)

    def _moe(self, l, W, a8, R, s_R, s_xn):
        A = self.A
        s_rl = self.sa(f"L{l}.rlogit")
        tid = self.tensor(f"L{l}.router", W(l, "router"), s_xn, np.full(A.n_exp, s_rl))
        self.emit(isa.MATVEC, f0=isa.F_OW16 if self.act16 else 0, f1=a8("rlogit"), f2=a8("xn"), f3=tid)
        sig = lambda x: np.minimum(1 / (1 + np.exp(-x)), 32767 / 32768.0)
        if self.act16:
            lsig = self.lut_any(sig, s_rl, 1 / 32768.0)
        else:
            lsig = self.lut(sig, s_rl, 1 / 32768.0, bits=16)
        cbq = np.round(W(l, "cbias") * 32768.0).astype(np.int64)
        wmax = 32767.0 if self.act16 else 127.0
        if A.norm_topk:
            s_w = A.routed_scale / wmax
            Mw, SHw = qmul(A.routed_scale / (s_w * 2.0 ** 23))
        else:
            s_w = self.sa(f"L{l}.w")
            Mw, SHw = qmul(A.routed_scale / (32768.0 * s_w))
        self.scales[f"L{l}.w_int"] = s_w
        self.emit(isa.ROUTER, f0=(isa.F_NORMTOPK if A.norm_topk else 0) | (isa.F_INTERP | isa.F_OW16 if self.act16 else 0),
                  f1=a8("w"), f2=a8("rlogit"), f3=A.n_exp,
                  f4=A.topk, f5=lsig, f6=self.crom(cbq), f7=Mw, f8=SHw)
        if self.act16:
            return self._moe_experts16(l, W, a8, R, s_R, s_xn, s_w)
        # experts: tensors up_e, down_e interleaved (stride 2); relu^2 LUT per expert (stride 1)
        seen = [self.amax[f"L{l}.e{e}.up"] for e in range(A.n_exp) if f"L{l}.e{e}.up" in self.amax]
        fb = max(seen) if seen else 1.0
        s_r, s_rw = self.s8(f"L{l}.relu2"), self.s8(f"L{l}.rw")
        relu2 = lambda x: np.maximum(x, 0) ** 2
        up0 = lut0 = None
        for e in range(A.n_exp):
            s_up = max(self.amax.get(f"L{l}.e{e}.up", fb), 1e-12) / 127.0
            self.scales[f"L{l}.e{e}.up"] = s_up
            w = W(l, "up", e)
            t_up = self.tensor(f"L{l}.e{e}.up", w, s_xn, np.full(w.shape[0], s_up))
            self.tensor(f"L{l}.e{e}.down", W(l, "down", e), s_rw, np.full(A.d, s_R))
            lt = self.lut(relu2, s_up, s_r)
            up0 = t_up if e == 0 else up0
            lut0 = lt if e == 0 else lut0
        m, sh = qmul(s_r * s_w / s_rw)
        n_up = A.e_inter
        for j in range(A.topk):
            ind = dict(f14=j, f15=2)
            self.emit(isa.MATVEC, f0=isa.F_IND, f1=a8("up"), f2=a8("xn"), f3=up0, **ind)
            self.emit(isa.LUT, f0=isa.F_IND, f1=a8("relu"), f2=a8("up"), f4=n_up, f9=lut0, f14=j, f15=1)
            self.emit(isa.EWMUL, f0=isa.F_BSCALAR, f1=a8("rw"), f2=a8("relu"), f3=a8("w") + j, f4=n_up, f10=m, f11=sh)
            self.emit(isa.MATVEC, f0=isa.F_IND | isa.F_ACC, f1=R, f2=a8("rw"), f3=up0 + 1, **ind)
        s_su, s_sr = self.s8(f"L{l}.s_up"), self.s8(f"L{l}.s_relu2")
        w = W(l, "s_up")
        tid = self.tensor(f"L{l}.s_up", w, s_xn, np.full(w.shape[0], s_su))
        self.emit(isa.MATVEC, f1=a8("up"), f2=a8("xn"), f3=tid)
        self.emit(isa.LUT, f1=a8("relu"), f2=a8("up"), f4=A.s_inter, f9=self.lut(relu2, s_su, s_sr))
        tid = self.tensor(f"L{l}.s_down", W(l, "s_down"), s_sr, np.full(A.d, s_R))
        self.emit(isa.MATVEC, f0=isa.F_ACC, f1=R, f2=a8("relu"), f3=tid)

    def _moe_experts16(self, l, W, a8, R, s_R, s_xn, s_w):
        """int16 activations: up outputs share one per-layer scale; relu^2 = EWMUL(u, u) with F_RELU."""
        A = self.A
        ups = [v for k, v in self.amax.items() if k.startswith(f"L{l}.e") and k.endswith(".up")]
        self.amax[f"L{l}.up"] = max(ups) if ups else 1.0
        s_u, s_r, s_rw = self.s16(f"L{l}.up"), self.s16(f"L{l}.relu2"), self.s16(f"L{l}.rw")
        up0 = None
        for e in range(A.n_exp):
            w = W(l, "up", e)
            t_up = self.tensor(f"L{l}.e{e}.up", w, s_xn, np.full(w.shape[0], s_u))
            self.tensor(f"L{l}.e{e}.down", W(l, "down", e), s_rw, np.full(A.d, s_R))
            up0 = t_up if e == 0 else up0
        m2, sh2 = qmul(s_u * s_u / s_r)
        mw, shw = qmul(s_r * s_w / s_rw)
        F = isa.F_OW16
        for j in range(A.topk):
            ind = dict(f14=j, f15=2)
            self.emit(isa.MATVEC, f0=isa.F_IND | F, f1=a8("up"), f2=a8("xn"), f3=up0, **ind)
            self.emit(isa.EWMUL, f0=F | isa.F_RELU, f1=a8("relu"), f2=a8("up"), f3=a8("up"), f4=A.e_inter,
                      f10=m2, f11=sh2)
            self.emit(isa.EWMUL, f0=F | isa.F_BSCALAR, f1=a8("rw"), f2=a8("relu"), f3=a8("w") + j, f4=A.e_inter,
                      f10=mw, f11=shw)
            self.emit(isa.MATVEC, f0=isa.F_IND | isa.F_ACC, f1=R, f2=a8("rw"), f3=up0 + 1, **ind)
        s_su, s_sr = self.s16(f"L{l}.s_up"), self.s16(f"L{l}.s_relu2")
        w = W(l, "s_up")
        tid = self.tensor(f"L{l}.s_up", w, s_xn, np.full(w.shape[0], s_su))
        self.emit(isa.MATVEC, f0=F, f1=a8("up"), f2=a8("xn"), f3=tid)
        m2, sh2 = qmul(s_su * s_su / s_sr)
        self.emit(isa.EWMUL, f0=F | isa.F_RELU, f1=a8("relu"), f2=a8("up"), f3=a8("up"), f4=A.s_inter,
                  f10=m2, f11=sh2)
        tid = self.tensor(f"L{l}.s_down", W(l, "s_down"), s_sr, np.full(A.d, s_R))
        self.emit(isa.MATVEC, f0=isa.F_ACC, f1=R, f2=a8("relu"), f3=tid)
