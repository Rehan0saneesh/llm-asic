"""
MoS integer numerics — the single source of truth shared by the golden model and the RTL generators.

Everything here is integer-exact so RTL can match it bit-for-bit:
  weights      : INT4 symmetric, per-output-channel scale        w_real = w_q * s_w[row]
  activations  : INT8 symmetric, per-tensor STATIC scale         x_real = x_q * s_x
  accumulator  : INT32 (wraps never happen for the dims we use; generator asserts the bound)
  requantize   : y_q = sat8( (acc * M[row] + (1 << (SH[row]-1))) >> SH[row] )
                 M[row] in [2^14, 2^15], SH[row] in [1, SH_MAX]: M/2^SH ~= s_w[row] * s_x / s_y  (fits 16 bits;
                 one bit of headroom unused)
                 Both are hardwired per-row constants (free in a model-on-silicon design).
Rounding is round-half-up via the added bias, arithmetic shift right (floor) — identical in SV with >>>.
"""
from __future__ import annotations

import numpy as np

W_BITS = 4
A_BITS = 8
ACC_BITS = 32
M_BITS = 16      # requant multiplier width (unsigned)
SH_MAX = 46      # max requant shift

W_MIN, W_MAX = -(1 << (W_BITS - 1)), (1 << (W_BITS - 1)) - 1      # -8..7
A_MIN, A_MAX = -(1 << (A_BITS - 1)), (1 << (A_BITS - 1)) - 1      # -128..127


def quantize_weights(w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """float [out, in] -> (int4 [out, in] as int8 array, per-row float scale)."""
    amax = np.abs(w).max(axis=1)
    amax[amax == 0] = 1.0
    s = amax / W_MAX
    q = np.clip(np.round(w / s[:, None]), W_MIN, W_MAX).astype(np.int8)
    return q, s


def requant_multipliers(s_w: np.ndarray, s_x: float, s_y: float) -> tuple[np.ndarray, np.ndarray]:
    """Return (M, SH) per row with M normalised to [2^14, 2^15] (2^14 only at float rounding edges)."""
    r = np.asarray(s_w, dtype=np.float64) * s_x / s_y
    # dead rows (real checkpoints have some, e.g. weights ~1e-38): any |acc| <= 2^31 times r < 2^-31 rounds to 0,
    # and so does the smallest hardwired gain M=2^15, SH=SH_MAX -> clamp instead of failing. Bit-exact either way.
    r = np.maximum(r, np.exp2(M_BITS - 1 - SH_MAX))
    sh = np.floor(M_BITS - 1 - np.log2(r)).astype(np.int64)
    m = np.round(r * np.exp2(sh)).astype(np.int64)
    over = m >= (1 << M_BITS)                    # rounding pushed it to 2^16
    m[over] >>= 1
    sh[over] -= 1
    if (sh < 1).any() or (sh > SH_MAX).any():
        raise ValueError("requant scale out of range")
    return m, sh


def sat(x: np.ndarray, bits: int = A_BITS) -> np.ndarray:
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    return np.clip(x, lo, hi)


def requant(acc: np.ndarray, m: np.ndarray, sh: np.ndarray) -> np.ndarray:
    acc = acc.astype(object)                           # python ints: no int64 overflow at large shifts
    y = np.array([(int(a) * int(mm) + (1 << (int(s) - 1))) >> int(s) for a, mm, s in
                  zip(np.ravel(acc), np.broadcast_to(m, np.shape(acc)).ravel(),
                      np.broadcast_to(sh, np.shape(acc)).ravel())], dtype=np.int64).reshape(np.shape(acc))
    return sat(y).astype(np.int8)


def matvec(wq: np.ndarray, x: np.ndarray, m: np.ndarray, sh: np.ndarray) -> np.ndarray:
    """Bit-exact golden for the hardwired matvec unit: int4 W[out,in] @ int8 x[in] -> int8 y[out]."""
    acc = wq.astype(np.int64) @ x.astype(np.int64)
    assert np.abs(acc).max(initial=0) < (1 << (ACC_BITS - 1))
    return requant(acc, m, sh)


def acc_bound(n_in: int) -> int:
    """Worst-case |acc| for an n_in dot product (used by the generator to size adders)."""
    return n_in * (-W_MIN) * (-A_MIN)


# --------------------------------------------------------------------------- grouped INT4 (two-level scales)
# Real checkpoints (Nemotron 3 Nano) lose too much with one scale per row. Group format, still all-integer:
#   w ~= q[r, c] * k[r, g(c)] * s_unit[r]      q: INT4, k: UINT8 in [1, 255] per (row, group of G columns)
#   acc[r] = sum_g k[r, g] * (sum_{c in g} q[r, c] * x[c])        (one 8-bit multiply per G MACs)
#   y[r]   = requant(acc[r], M[r], SH[r])  with M/2^SH ~= s_unit[r] * s_x / s_y
K_BITS = 8
K_MAX = (1 << K_BITS) - 1


def quantize_weights_grouped(w: np.ndarray, g: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """float [out, in] -> (int4 q, uint8 k [out, in/g], per-row s_unit)."""
    out_n, in_n = w.shape
    assert in_n % g == 0, (in_n, g)
    wg = w.reshape(out_n, in_n // g, g)
    gmax = np.abs(wg).max(axis=2)
    rmax = gmax.max(axis=1)
    rmax[rmax == 0] = 1.0
    s_unit = rmax / W_MAX / K_MAX
    k = np.clip(np.ceil(gmax / rmax[:, None] * K_MAX), 1, K_MAX).astype(np.uint8)   # ceil: group max stays in range
    s = (k.astype(np.float64) * s_unit[:, None])[:, :, None]
    q = np.clip(np.rint(wg / s), W_MIN, W_MAX).astype(np.int8).reshape(out_n, in_n)
    return q, k, s_unit


def dequant_grouped(q: np.ndarray, k: np.ndarray, s_unit: np.ndarray) -> np.ndarray:
    g = q.shape[1] // k.shape[1]
    return (q.reshape(q.shape[0], k.shape[1], g) * (k.astype(np.float64) * s_unit[:, None])[:, :, None]
            ).reshape(q.shape)


def matvec_grouped(wq: np.ndarray, k: np.ndarray, x: np.ndarray, m: np.ndarray, sh: np.ndarray) -> np.ndarray:
    """Bit-exact golden for the grouped hardwired matvec."""
    out_n, in_n = wq.shape
    g = in_n // k.shape[1]
    part = (wq.astype(np.int64).reshape(out_n, -1, g) * x.astype(np.int64).reshape(1, -1, g)).sum(axis=2)
    acc = (part * k.astype(np.int64)).sum(axis=1)
    assert np.abs(acc).max(initial=0) < (1 << 62)
    return requant(acc, m, sh)


def acc_bound_grouped(n_in: int) -> int:
    return acc_bound(n_in) * K_MAX
