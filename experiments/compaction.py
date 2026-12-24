#!/usr/bin/env python3
"""
Stage 1 — does the MOS-C Compaction Engine keep the model's memory intact?

Passkey retrieval through a KV compaction, emulating exactly what the chip would do:
  1. Prefill a long chat context (random distractor sentences + one pass key at a chosen depth).
  2. KV fills up -> compact it to BUDGET slots. The engine does NOT know the future question:
     scores come only from the last OBS tokens of ordinary context (no SnapKV question-peeking).
  3. Ask for the pass key; greedy-decode; check the answer.

Policies
  full     : no compaction (upper bound)
  recent   : StreamingLLM — 4 sink tokens + most recent tokens            (cheapest hardware)
  evict    : sinks + recent window + top attention-score tokens per KV head (H2O/SnapKV-style)
  merge    : like evict, but each dropped token is folded into its nearest kept neighbour
             (score-weighted average of K and V) instead of being discarded

Position modes (a hardware design decision — see ARCH.md "RoPE-on-read")
  keep     : kept keys keep their original RoPE positions; new tokens continue at position L
  reindex  : keys are re-rotated to compact positions 0..BUDGET-1; new tokens continue at BUDGET
             (what the chip does by storing un-rotated K and applying RoPE at read time)

  .venv/bin/python experiments/compaction.py --lengths 2048 4096 --budgets 512 1024
"""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

import torch
import torch.nn.functional as F
from transformers import AutoModelForCausalLM, AutoTokenizer, DynamicCache

torch.set_grad_enabled(False)
SINKS = 4
RECENT = 128
OBS = 64

NAMES = ["Alice", "Bruno", "Chen", "Dara", "Emeka", "Farah", "Goran", "Hana", "Ivan", "Jun", "Kofi", "Lena"]
PLACES = ["the library", "the harbor", "the bakery", "the station", "the museum", "the garden", "the lab"]
ITEMS = ["a red umbrella", "three oranges", "a brass key", "an old map", "a blue notebook", "a broken clock"]
VERBS = ["found", "bought", "lost", "painted", "borrowed", "repaired", "hid"]


def filler_sentence(rng: random.Random) -> str:
    t = rng.randrange(4)
    if t == 0:
        return f"{rng.choice(NAMES)} {rng.choice(VERBS)} {rng.choice(ITEMS)} near {rng.choice(PLACES)}."
    if t == 1:
        return f"Room {rng.randrange(100, 999)} at {rng.choice(PLACES)} opens at {rng.randrange(1, 12)} o'clock."
    if t == 2:
        return f"On day {rng.randrange(1, 365)}, {rng.choice(NAMES)} walked {rng.randrange(2, 40)} kilometers."
    return f"The weather near {rng.choice(PLACES)} was {rng.choice(['calm', 'windy', 'grey', 'bright'])} again."


def build_prompt(tok, length: int, depth: float, key: str, rng: random.Random) -> tuple[torch.Tensor, torch.Tensor]:
    needle = f" Important: the secret pass key is {key}. Remember it."
    sents, n = [], 0
    target = length - 120
    while n < target:
        s = " " + filler_sentence(rng)
        sents.append(s)
        n += len(tok(s, add_special_tokens=False).input_ids)
    sents.insert(int(len(sents) * depth), needle)
    msgs = [{"role": "system", "content": "You are a helpful assistant with a perfect memory."},
            {"role": "user", "content": "Read these notes carefully." + "".join(sents)},
            {"role": "assistant", "content": "I have read all the notes."}]
    ctx = tok.apply_chat_template(msgs, tokenize=False)
    q = tok.apply_chat_template([{"role": "user", "content": "What is the secret pass key? Reply with only the number."}],
                                tokenize=False, add_generation_prompt=True)
    # strip a second default system prompt that some templates prepend to the question
    if "<|im_start|>system" in q:
        q = q[q.index("<|im_start|>user"):]
    return (tok(ctx, return_tensors="pt", add_special_tokens=False).input_ids,
            tok(q, return_tensors="pt", add_special_tokens=False).input_ids)


# ------------------------------------------------------------------- RoPE helpers
def rope_inv_freq(cfg, head_dim: int) -> torch.Tensor:
    theta = getattr(cfg, "rope_theta", None)
    if theta is None:
        theta = (getattr(cfg, "rope_parameters", None) or {}).get("rope_theta", 10000.0)
    return 1.0 / (theta ** (torch.arange(0, head_dim, 2, dtype=torch.float64) / head_dim))


def rotate(k: torch.Tensor, delta: torch.Tensor, inv_freq: torch.Tensor) -> torch.Tensor:
    """Rotate already-RoPE'd keys k [..., T, D] by position delta [..., T] (rotate_half convention)."""
    ang = delta.to(torch.float64).unsqueeze(-1) * inv_freq            # [..., T, D/2]
    cos = torch.cat([ang.cos(), ang.cos()], -1).to(k.dtype)
    sin = torch.cat([ang.sin(), ang.sin()], -1).to(k.dtype)
    h = k.shape[-1] // 2
    rot = torch.cat([-k[..., h:], k[..., :h]], -1)
    return k * cos + rot * sin


# ------------------------------------------------------------------- cache helpers
def cache_kv(cache) -> list[tuple[torch.Tensor, torch.Tensor]]:
    if hasattr(cache, "layers"):
        return [(l.keys, l.values) for l in cache.layers]
    return [(cache.key_cache[i], cache.value_cache[i]) for i in range(len(cache.key_cache))]


def make_cache(kvs) -> DynamicCache:
    c = DynamicCache()
    for i, (k, v) in enumerate(kvs):
        c.update(k.contiguous(), v.contiguous(), i)
    return c


def prefill(model, ids: torch.Tensor, chunk: int = 512):
    """Chunked prefill; returns cache and per-layer attention scores of the last OBS tokens."""
    cache = DynamicCache()
    T = ids.shape[1]
    split = T - OBS
    for s in range(0, split, chunk):
        e = min(s + chunk, split)
        model(input_ids=ids[:, s:e], past_key_values=cache, use_cache=True,
              position_ids=torch.arange(s, e).unsqueeze(0), cache_position=torch.arange(s, e))
    out = model(input_ids=ids[:, split:], past_key_values=cache, use_cache=True, output_attentions=True,
                position_ids=torch.arange(split, T).unsqueeze(0), cache_position=torch.arange(split, T))
    return out.past_key_values, out.attentions


def select(policy: str, attn, kv_heads: int, T: int, budget: int):
    """Return per-layer index tensors [kv_heads, budget] of kept token positions (sorted)."""
    keep = []
    for a in attn:                                       # a: [1, q_heads, OBS, T]
        if policy == "recent":
            idx = torch.cat([torch.arange(SINKS), torch.arange(T - (budget - SINKS), T)])
            keep.append(idx.unsqueeze(0).expand(kv_heads, -1))
            continue
        s = a[0].float().sum(1)                          # [q_heads, T]
        s = s.view(kv_heads, -1, T).sum(1)               # GQA groups -> [kv_heads, T]
        s = F.avg_pool1d(s.unsqueeze(1), 7, 1, 3, count_include_pad=False).squeeze(1)  # SnapKV smoothing
        s[:, :SINKS] = float("inf")
        s[:, T - RECENT:] = float("inf")
        idx = s.topk(budget, dim=-1).indices.sort(-1).values
        keep.append(idx)
    return keep


def compact(cache, attn, policy: str, budget: int, mode: str, inv_freq) -> tuple[DynamicCache, int]:
    kvs = cache_kv(cache)
    _, H, T, D = kvs[0][0].shape
    keep = select(policy, attn, H, T, budget)
    new = []
    for (k, v), idx, a in zip(kvs, keep, attn):
        gi = idx.view(1, H, budget, 1).expand(1, H, budget, D)
        kk, vv = k.gather(2, gi), v.gather(2, gi)
        if policy == "merge":
            # fold every dropped token into the nearest kept token, weighted by its attention score
            s = a[0].float().sum(1).view(H, -1, T).sum(1) + 1e-6           # [H, T]
            for h in range(H):
                kept = idx[h]
                near = torch.bucketize(torch.arange(T), kept).clamp(max=budget - 1)
                prev = (near - 1).clamp(min=0)
                use_prev = (torch.arange(T) - kept[prev]).abs() < (kept[near] - torch.arange(T)).abs()
                tgt = torch.where(use_prev, prev, near)                     # slot each token maps to
                w = s[h]
                wsum = torch.zeros(budget).index_add_(0, tgt, w)
                vsum = torch.zeros(budget, D).index_add_(0, tgt, v[0, h].float() * w[:, None])
                # keys: re-rotate each source to its target slot's position before averaging
                ksrc = rotate(k[0, h].float(), (kept[tgt] - torch.arange(T)).float(), inv_freq)
                ksum = torch.zeros(budget, D).index_add_(0, tgt, ksrc * w[:, None])
                kk[0, h] = (ksum / wsum[:, None]).to(k.dtype)
                vv[0, h] = (vsum / wsum[:, None]).to(v.dtype)
        if mode == "reindex":
            delta = torch.arange(budget).view(1, 1, budget) - idx.view(1, H, budget)
            kk = rotate(kk, delta.float(), inv_freq)
        new.append((kk, vv))
    next_pos = budget if mode == "reindex" else T
    return make_cache(new), next_pos


def answer(model, tok, cache, q_ids: torch.Tensor, next_pos: int, max_new: int = 10) -> str:
    L = cache_kv(cache)[0][0].shape[2]
    n = q_ids.shape[1]
    out = model(input_ids=q_ids, past_key_values=cache, use_cache=True,
                position_ids=torch.arange(next_pos, next_pos + n).unsqueeze(0),
                cache_position=torch.arange(L, L + n))
    toks = []
    pos, cpos = next_pos + n, L + n
    for _ in range(max_new):
        t = out.logits[0, -1].argmax().item()
        if t == tok.eos_token_id or t in (tok.convert_tokens_to_ids("<|im_end|>"),):
            break
        toks.append(t)
        out = model(input_ids=torch.tensor([[t]]), past_key_values=out.past_key_values, use_cache=True,
                    position_ids=torch.tensor([[pos]]), cache_position=torch.tensor([cpos]))
        pos += 1
        cpos += 1
    return tok.decode(toks)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-0.5B-Instruct")
    ap.add_argument("--lengths", type=int, nargs="+", default=[2048, 4096])
    ap.add_argument("--budgets", type=int, nargs="+", default=[512, 1024])
    ap.add_argument("--depths", type=float, nargs="+", default=[0.1, 0.5, 0.9])
    ap.add_argument("--trials", type=int, default=2)
    ap.add_argument("--out", default="experiments/results_compaction.jsonl")
    a = ap.parse_args()

    torch.set_num_threads(4)
    tok = AutoTokenizer.from_pretrained(a.model)
    model = AutoModelForCausalLM.from_pretrained(a.model, dtype=torch.float32, attn_implementation="eager").eval()
    cfg = model.config
    head_dim = getattr(cfg, "head_dim", None) or cfg.hidden_size // cfg.num_attention_heads
    inv_freq = rope_inv_freq(cfg, head_dim)
    rng = random.Random(0)
    out = Path(a.out)
    out.parent.mkdir(exist_ok=True)

    combos = [("full", "keep")] + [(p, m) for p in ["recent", "evict", "merge"] for m in ["keep", "reindex"]]
    tally: dict[tuple, list[int]] = {}
    with out.open("w") as fo:
        for L in a.lengths:
            for depth in a.depths:
                for trial in range(a.trials):
                    key = str(rng.randrange(10000, 99999))
                    ctx, q = build_prompt(tok, L, depth, key, rng)
                    t0 = time.time()
                    cache, attn = prefill(model, ctx)
                    T = ctx.shape[1]
                    for B in a.budgets:
                        for pol, mode in combos:
                            if pol == "full" and B != a.budgets[0]:
                                continue
                            if pol == "full":
                                c2, nxt = make_cache(cache_kv(cache)), T
                            else:
                                c2, nxt = compact(cache, attn, pol, B, mode, inv_freq)
                            ans = answer(model, tok, c2, q, nxt)
                            ok = key in ans
                            kb = "-" if pol == "full" else B
                            tally.setdefault((L, kb, pol, mode), []).append(int(ok))
                            rec = dict(L=T, budget=kb, depth=depth, policy=pol, mode=mode, key=key,
                                       answer=ans.strip(), correct=ok)
                            fo.write(json.dumps(rec) + "\n")
                            fo.flush()
                    print(f"L={T} depth={depth} trial={trial} done in {time.time() - t0:.0f}s", flush=True)

    print(f"\n{'ctx':>6} {'budget':>7} {'policy':<8} {'positions':<9} {'accuracy':>9}")
    for (L, B, pol, mode), v in sorted(tally.items(), key=lambda kv: (kv[0][0], str(kv[0][1]), kv[0][2], kv[0][3])):
        print(f"{L:>6} {B!s:>7} {pol:<8} {mode:<9} {sum(v)}/{len(v):<3} ({100 * sum(v) / len(v):.0f}%)")


if __name__ == "__main__":
    main()
