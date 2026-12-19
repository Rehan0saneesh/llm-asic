"""
MoS chip ISA and its bit-exact golden executor. THIS FILE IS THE SPEC the RTL (rtl/chip/) must match.

The chip is a microcoded vector machine with hardwired constants:
  WROM   weights: word = LANES int4 nibbles (rows rb*L..rb*L+L-1, one column j); KROM: LANES uint8 group multipliers;
         RQROM: per-row requant {SH[5:0], M[15:0]}; TDESC: per-tensor {wbase, kbase, rqbase, rows, cols}
  LROM   256-entry 16-bit tables (SiLU, relu^2, sigmoid, softplus/exp for the SSM, exp2/reciprocal/rsqrt)
  CROM   32-bit per-channel constants (norm gamma, conv taps/bias/scale, SSM D, router correction bias)
  PROG   the microcode; one pass of PROG = one token. END bumps POS.
  VMEM   the only RAM: 16-bit words below R8, 8-bit words from R8 up (both read sign-extended).

Arithmetic helpers (all integers, python semantics == RTL semantics):
  rshr(v, s) = (v + 2^(s-1)) >> s   (arithmetic, s=0: v)        sat(v, b): clamp to signed b bits
Every op below is defined by Chip._<op>. Integer widths needed are noted in rtl/chip/README.md.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# opcodes
END, MATVEC, EMBED, NORM, LUT, EWMUL, CONV, SSM, ATTN, ROUTER, ARGMAX = range(11)
OPNAMES = ["END", "MATVEC", "EMBED", "NORM", "LUT", "EWMUL", "CONV", "SSM", "ATTN", "ROUTER", "ARGMAX"]
NF = 16          # 32-bit fields per instruction (f[0] = flags)
# flags (f[0])
F_ACC, F_OW16, F_IND, F_BSCALAR, F_NORMTOPK, F_RELU, F_BONE, F_INTERP, F_AUX, F_GEPS = (1, 2, 4, 8, 16, 32, 64, 128,
                                                                              256, 512)

# LROM fixed tables (ids)
LUT_RSQ, LUT_EXP, LUT_RCP = 0, 1, 2
EXP_STEP = 0.05          # LUT_EXP[i] = round(65535 * exp(-i * EXP_STEP))


LFSR_SEED = 0xACE1        # sampler LFSR reset value (16-bit Fibonacci, taps 16,14,13,11; 8 steps per vocab element)


def lfsr8(l: int) -> int:
    for _ in range(8):
        l = ((l << 1) | (((l >> 15) ^ (l >> 13) ^ (l >> 12) ^ (l >> 10)) & 1)) & 0xFFFF
    return l


def add_sampler(img, s_lg: float | None = None) -> "Image":
    """Gumbel-max sampling for ARGMAX: append a 256-entry noise LUT and point the ARGMAX instruction at it
    (f9 = LUT id, f11 = shift). On chip: score_i = logit_i + rshr(G[lfsr>>8] * tq, f11), tq = temperature * 16
    (tq = 0 -> plain greedy argmax). G[u] = -ln(-ln((u+0.5)/256)) in logit codes << f11 / 16."""
    s_lg = s_lg or img.meta["scales"]["logits"]
    p = (np.arange(256) + 0.5) / 256
    g = -np.log(-np.log(p)) / s_lg / 16.0                # logit codes per (tq = 1)
    sh = int(np.clip(np.floor(np.log2(32767.0 / np.abs(g).max())), 0, 63))
    gt = np.clip(np.round(g * 2.0 ** sh), -32768, 32767).astype(np.int64)
    img.luts.append(gt & 0xFFFF)
    lid = len(img.luts) - 1
    for ins in img.prog:
        if ins[0] == ARGMAX:
            ins[1 + 9], ins[1 + 11] = lid, sh
    img.meta["sampler"] = dict(lut=lid, shift=sh)
    return img


def rshr(v, s):
    v = np.asarray(v, dtype=np.int64)
    s = np.asarray(s, dtype=np.int64)
    return np.where(s > 0, (v + (np.int64(1) << np.maximum(s - 1, 0))) >> s, v)


def sat(v, b):
    return np.clip(v, -(1 << (b - 1)), (1 << (b - 1)) - 1)


def bitlen(v: int) -> int:
    return int(v).bit_length()


def fixed_tables() -> list[np.ndarray]:
    i = np.arange(256)
    rsq = np.minimum(65535, np.round(2.0 ** 23 / np.sqrt(i * 256 + 128))).astype(np.int64)
    ex = np.round(65535 * np.exp(-i * EXP_STEP)).astype(np.int64)
    rcp = np.zeros(256, dtype=np.int64)
    rcp[128:] = np.round(2.0 ** 23 / (np.arange(128, 256) + 0.5))
    return [rsq, ex, rcp]


def norm_recip(S: int, rcp: np.ndarray) -> tuple[int, int]:
    """S >= 1 -> (r, sh) with S ~= 2^23 * 2^sh / r ; m = S normalised into [128, 256)."""
    S = max(int(S), 1)
    sh = bitlen(S) - 8
    m = S >> sh if sh >= 0 else S << -sh
    return int(rcp[m]), sh


@dataclass
class Tensor:
    name: str
    q: np.ndarray            # int8 [rows, cols] values in [-8, 7]
    k: np.ndarray            # uint8 [rows, cols // GS]
    m: np.ndarray            # [rows] requant multiplier
    sh: np.ndarray           # [rows]

    @property
    def shape(self):
        return self.q.shape

    def rows(self, r0, r1):
        return self.q[r0:r1], self.k[r0:r1]


@dataclass
class Image:
    lanes: int
    gs: int
    vmem_words: int
    r8: int                  # first 8-bit VMEM address
    xw: int = 8              # matvec activation width: 8 (int8 inputs) or 16 (int16 inputs)
    tensors: list[Tensor] = field(default_factory=list)
    luts: list[np.ndarray] = field(default_factory=list)    # each 256 x 16-bit (stored as python ints, raw)
    crom: list[int] = field(default_factory=list)            # signed 32-bit
    prog: list[list[int]] = field(default_factory=list)      # [op, f0..f15]
    meta: dict = field(default_factory=dict)

    def tid(self, name: str) -> int:
        return [t.name for t in self.tensors].index(name)


class Chip:
    """Golden executor. step(tok) -> next token (argmax)."""

    def __init__(self, img: Image, topk_max: int = 8):
        self.img = img
        self.vm = np.zeros(img.vmem_words, dtype=np.int64)
        self.pos = 0
        self.eidx = [0] * topk_max
        self.tokout = 0
        self.L = [np.asarray(t, dtype=np.int64) for t in img.luts]
        self.LF = np.concatenate(self.L) if self.L else np.zeros(0, dtype=np.int64)   # flat LROM (raw 16-bit)
        self.C = np.asarray(img.crom, dtype=np.int64)
        self.trace = None            # set to [] to record (pc, op) after each instruction
        self.temp = 0                # sampling temperature tq (T = tq / 16); 0 = greedy
        self.lfsr = LFSR_SEED

    # --- memory ---------------------------------------------------------------------------------------------
    def rd16(self, a, n=1):
        return self.vm[a:a + n].copy()

    def rd8(self, a, n=1):
        v = self.vm[a:a + n] & 0xFF
        return np.where(v >= 128, v - 256, v)

    def wr(self, a, v):
        v = np.atleast_1d(np.asarray(v, dtype=np.int64))
        n = len(v)
        assert 0 <= a and a + n <= len(self.vm), (a, n)
        if a + n > self.img.r8:                             # region straddle not allowed
            assert a >= self.img.r8, ("straddle", a, n)
            assert v.min() >= -128 and v.max() <= 127, ("8-bit region overflow", a, v.min(), v.max())
        else:
            assert v.min() >= -32768 and v.max() <= 32767
        self.vm[a:a + n] = v

    def lut(self, tid, idx):
        return self.L[tid][np.asarray(idx) & 0xFF]

    def interp(self, tid, x, signed=True):
        """int16 x -> 257-knot linear interpolation (knots every 256 codes) of LUT slots tid, tid+1."""
        x = np.asarray(x, dtype=np.int64)
        i = (x >> 8) + 128
        fr = x & 0xFF
        L0, L1 = self.LF[tid * 256 + i], self.LF[tid * 256 + i + 1]
        if signed:
            L0, L1 = np.where(L0 >= 32768, L0 - 65536, L0), np.where(L1 >= 32768, L1 - 65536, L1)
        return L0 + rshr((L1 - L0) * fr, 8)

    def lut_s(self, tid, idx):
        v = self.lut(tid, idx)
        return np.where(v >= 32768, v - 65536, v)

    # --- run ------------------------------------------------------------------------------------------------
    def reset(self):
        self.vm[:] = 0
        self.pos = 0
        self.lfsr = LFSR_SEED

    def step(self, tok: int) -> int:
        self.tok = int(tok)
        for pc, ins in enumerate(self.img.prog):
            op, f = ins[0], ins[1:]
            if op == END:
                self.pos += 1
                break
            getattr(self, "_" + OPNAMES[op].lower())(f)
            if self.trace is not None:
                self.trace.append((pc, OPNAMES[op], self.vm.copy()))
        return self.tokout

    # --- ops --------------------------------------------------------------------------------------------------
    def _tensor(self, f, base_field):
        t = f[base_field]
        if f[0] & F_IND:
            t += self.eidx[f[14]] * f[15]
        return self.img.tensors[t]

    def _matvec(self, f):
        # f1=dst f2=src f3=tid ; F_ACC accumulate (sat16) into dst ; F_OW16 sat16 else sat8 ; F_IND: tid += eidx[f14]*f15
        T = self._tensor(f, 3)
        R, Cn = T.shape
        x = self.rd16(f[2], Cn) if self.img.xw == 16 else self.rd8(f[2], Cn)
        g = self.img.gs
        acc = np.zeros(R, dtype=np.int64)
        for r0 in range(0, R, 4096):                      # row chunks: bounded memory for huge tensors
            q, k = T.rows(r0, min(R, r0 + 4096))
            part = (q.astype(np.int64).reshape(len(q), -1, g) * x.reshape(1, -1, g)).sum(axis=2)
            acc[r0:r0 + len(q)] = (part * k.astype(np.int64)).sum(axis=1)
        y = sat(rshr(acc * T.m, T.sh), 16 if (f[0] & (F_OW16 | F_ACC)) else 8)
        if f[0] & F_ACC:
            y = sat(self.rd16(f[1], R) + y, 16)
        self.wr(f[1], y)

    def _embed(self, f):
        # f1=dst f3=tid ; row = TOK
        T = self.img.tensors[f[3]]
        r = self.tok
        q, k = T.rows(r, r + 1)
        v = q[0].astype(np.int64) * np.repeat(k[0].astype(np.int64), self.img.gs)
        self.wr(f[1], sat(rshr(v * T.m[r], T.sh[r]), 16))

    def _norm(self, f):
        # f1=dst(int8, or int16 with F_OW16) f2=src(int16) f4=n f5=group f6=CROM base: per channel
        # {SH[5:0] << 24 | G[23:0] signed} f8=EPS
        # F_AUX: sum of squares from src (f2), numerator from f3 (gamma already applied there)
        n, gsz = f[4], f[5]
        v = self.rd16(f[2], n)
        num = self.rd16(f[3], n) if f[0] & F_AUX else v
        cw = self.C[f[6]:f[6] + n] & 0xFFFFFFFF
        G = np.where(cw & 0x800000, (cw & 0xFFFFFF) - (1 << 24), cw & 0xFFFFFF)
        SHc = (cw >> 24) & 0x3F
        out = np.zeros(n, dtype=np.int64)
        for g0 in range(0, n, gsz):
            vv = v[g0:g0 + gsz]
            eps = int(self.C[f[8] + g0 // gsz]) if f[0] & F_GEPS else f[8]      # F_GEPS: per-group EPS in CROM
            ss = int((vv * vv).sum()) + eps
            bl = bitlen(ss)
            e = max(0, (bl - 15) // 2)
            r = int(self.L[LUT_RSQ][(ss >> (2 * e)) >> 8])
            t = rshr(num[g0:g0 + gsz] * r, e + 8)
            out[g0:g0 + gsz] = sat(rshr(t * G[g0:g0 + gsz], SHc[g0:g0 + gsz]), 16 if f[0] & F_OW16 else 8)
        self.wr(f[1], out)

    def _lut(self, f):
        # f1=dst f2=src f4=n f9=lut id ; F_IND: lut += eidx[f14]*f15 ; src read as int8 ; output raw signed 16
        lid = f[9] + (self.eidx[f[14]] * f[15] if f[0] & F_IND else 0)
        if f[0] & F_INTERP:                                    # int16 input, interpolated table (2 slots)
            self.wr(f[1], self.interp(lid, self.rd16(f[2], f[4])))
        else:
            self.wr(f[1], self.lut_s(lid, self.rd8(f[2], f[4])))

    def _ewmul(self, f):
        # f1=dst f2=a f3=b f4=n f10=M f11=SH ; F_BSCALAR: b = vm[b] for all ; F_OW16 ; F_RELU: a, b = max(.,0)
        n = f[4]
        a = self.rd16(f[2], n)
        b = np.full(n, self.vm[f[3]]) if f[0] & F_BSCALAR else self.rd16(f[3], n)
        if f[0] & F_BONE:                                     # rescale: b = 1
            b = np.ones(n, dtype=np.int64)
        if f[0] & F_RELU:
            a, b = np.maximum(a, 0), np.maximum(b, 0)
        self.wr(f[1], sat(rshr(a * b * f[10], f[11]), 16 if f[0] & F_OW16 else 8))

    def _conv(self, f):
        # f1=dst f2=x f3=hist(3*n, 8-bit) f4=n f6=CROM base (3 words/channel: taps, bias, SH<<16|M)
        n = f[4]
        x = self.rd16(f[2], n)
        H = [self.rd16(f[3] + t * n, n) for t in range(3)]
        cw = self.C[f[6]:f[6] + 3 * n].reshape(n, 3)
        taps = [((cw[:, 0] >> (8 * t)) & 0xFF) for t in range(4)]
        taps = [np.where(w >= 128, w - 256, w) for w in taps]
        acc = taps[0] * H[0] + taps[1] * H[1] + taps[2] * H[2] + taps[3] * x + cw[:, 1]
        y = sat(rshr(acc * (cw[:, 2] & 0xFFFF), (cw[:, 2] >> 16) & 0x3F), 16 if f[0] & F_OW16 else 8)
        self.wr(f[3], H[1]); self.wr(f[3] + n, H[2]); self.wr(f[3] + 2 * n, x)
        self.wr(f[1], y)

    def _ssm(self, f):
        # f1=y(int16) f2=x f3=B f4=C f5=dt f6=state(int16) f7=H f8=P f9=N f10=hpg f11=lut_dt f12=lut_dA
        # f13=CROM base: [S1, S2] then per head [Mb, SHb, My, SHy, SD, Dq] (per-head state / output scales)
        # F_INTERP: int16 dt, 2-slot tables at lut+2h
        y, xa, ba, ca, dta, sta, H, P, N, hpg, ldt, lda, cb = f[1:14]
        S1, S2 = int(self.C[cb]), int(self.C[cb + 1])
        ip = bool(f[0] & F_INTERP)
        for h in range(H):
            Mb, SHb, My, SHy, SD, Dqh = (int(c) for c in self.C[cb + 2 + 6 * h:cb + 8 + 6 * h])
            g = h // hpg
            if ip:
                d16 = self.rd16(dta + h)
                dtv, dA = int(self.interp(ldt + 2 * h, d16, False)[0]), int(self.interp(lda + 2 * h, d16, False)[0])
            else:
                di = int(self.rd8(dta + h)[0])
                dtv, dA = int(self.lut(ldt + h, di)), int(self.lut(lda + h, di))
            x = self.rd16(xa + h * P, P)
            b = self.rd16(ba + g * N, N)
            c = self.rd16(ca + g * N, N)
            s = self.rd16(sta + h * P * N, P * N).reshape(P, N)
            dx = dtv * x                                              # [P]
            s2 = sat(rshr(s * dA + rshr(rshr(dx[:, None] * b[None, :], S1) * Mb, SHb), 16), 16)
            self.wr(sta + h * P * N, s2.reshape(-1))
            sc = (s2 * c[None, :]).sum(axis=1)
            acc = (sc << SD if SD >= 0 else rshr(sc, -SD)) + Dqh * x
            self.wr(y + h * P, sat(rshr(rshr(acc, S2) * My, SHy), 16))
            if f[0] & F_AUX:                                  # second output: per-channel scale (gamma folded)
                cw = self.C[f[15] + h * P:f[15] + (h + 1) * P] & 0xFFFFFFFF
                self.wr(f[14] + h * P, sat(rshr(rshr(acc, S2) * (cw & 0xFFFF), (cw >> 16) & 0x3F), 16))

    def _attn(self, f):
        # f1=dst(o,int8) f2=q f3=k_new f4=v_new f5=KV base f6=Hq f7=Hkv f8=hd f9=T f10=Ms f11=SHs f12=Mo f13=SHo
        # f14=log2(T) f15=Hq/Hkv (hardware conveniences)
        dst, qa, ka, va, kvb, Hq, Hk, hd, T, Ms, SHs, Mo, SHo = f[1:14]
        vb = kvb + T * Hk * hd
        ns = int(self.img.meta.get("kv_sinks", 0))       # pinned slots (never overwritten once the window wraps)
        slot = self.pos if self.pos < T else ns + (self.pos - ns) % (T - ns)
        nv = min(self.pos + 1, T)
        self.wr(kvb + slot * Hk * hd, self.rd16(ka, Hk * hd))
        self.wr(vb + slot * Hk * hd, self.rd16(va, Hk * hd))
        K = self.rd16(kvb, T * Hk * hd).reshape(T, Hk, hd)[:nv]
        V = self.rd16(vb, T * Hk * hd).reshape(T, Hk, hd)[:nv]
        rep = Hq // Hk
        out = np.zeros(Hq * hd, dtype=np.int64)
        for h in range(Hq):
            q = self.rd16(qa + h * hd, hd)
            s = K[:, h // rep, :] @ q
            mx = s.max()
            idx = np.minimum(rshr((mx - s) * Ms, SHs), 255)
            p = self.L[LUT_EXP][idx]
            S = int(p.sum())
            acc = (p[:, None] * V[:, h // rep, :]).sum(axis=0)
            r, shn = norm_recip(S, self.L[LUT_RCP])
            assert shn >= 8                                   # S >= LUT_EXP[0] = 65535
            t = rshr(acc * r, shn)
            out[h * hd:(h + 1) * hd] = sat(rshr(t * Mo, SHo), 16 if f[0] & F_OW16 else 8)
        self.wr(dst, out)

    def _router(self, f):
        # f1=dst(w,int8) f2=logits(int8) f3=n_exp f4=topk f5=sigmoid lut f6=CROM bias base f7=Mw f8=SHw ; F_NORMTOPK
        dst, la, ne, k, ls, cb, Mw, SHw = f[1:9]
        sc = self.interp(ls, self.rd16(la, ne)) if f[0] & F_INTERP else self.lut(ls, self.rd8(la, ne))
        ch = sc + self.C[cb:cb + ne]
        sel = []
        for j in range(k):
            best = None
            for e in range(ne):
                if e in sel:
                    continue
                if best is None or ch[e] > ch[best]:
                    best = e
            sel.append(best)
            self.eidx[j] = best
        w = []
        if f[0] & F_NORMTOPK:
            S = int(sum(int(sc[e]) for e in sel))
            r, shn = norm_recip(S, self.L[LUT_RCP])
            for e in sel:
                t = int(rshr((int(sc[e]) * r) << 8, shn + 8))          # shn >= -7
                w.append(int(sat(rshr(t * Mw, SHw), 16 if f[0] & F_OW16 else 8)))
        else:
            w = [int(sat(rshr(int(sc[e]) * Mw, SHw), 16 if f[0] & F_OW16 else 8)) for e in sel]
        self.wr(dst, np.array(w))

    def _argmax(self, f):
        # f2=src(int16) f4=n
        v = self.rd16(f[2], f[4])
        if "sampler" not in self.img.meta:
            self.tokout = int(np.argmax(v))
            return
        best, tok, l, tq = None, 0, self.lfsr, int(self.temp) & 0xFF
        for i, x in enumerate(v.tolist()):
            sc = int(x) + int(rshr(int(self.lut_s(f[9], l >> 8)) * tq, f[11]))
            if best is None or sc > best:
                best, tok = sc, i
            l = lfsr8(l)
        self.lfsr, self.tokout = l, tok
