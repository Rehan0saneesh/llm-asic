#!/usr/bin/env python3
"""
Stage 1, part 2: the SUMMARIZE and HYBRID compaction policies (the redesigned primary policy, ARCH.md §6).

Same passkey task as experiments/compaction.py, but the context is streamed through a fixed KV budget the way the
chip's policy sequencer would run it, with repeated compactions:
  1. Read notes into the cache until it holds BUDGET tokens.
  2. Compact: inject a hidden "summarize the notes so far" turn, let the model write a summary (<= SUMMARY tokens,
     greedy), then rebuild the cache as [pinned system/user prefix] + [summary] + [last RECENT note tokens], re-read
     from position 0 (positions stay inside the trained range: RoPE-on-read, compact positions).
  3. Continue reading; repeat 2 whenever the cache is full. Finally ask for the pass key.
HYBRID (--policy hybrid) also keeps, verbatim, the KEEP note tokens about to leave the cache that received the most
attention from the last OBS tokens (summed over layers and heads; no question-peeking): summarize carries what the
model chose to write down, the attention-ranked tokens carry what it is still looking at, eviction drops the rest.
The engine never sees the question. Earlier results (eviction/merge/recent) are in experiments/results_compaction.*.

  .venv/bin/python experiments/compaction_summarize.py --lengths 2048 4096 --budgets 512 1024 [--policy hybrid]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

sys.path.insert(0, str(Path(__file__).parent))
from compaction import build_prompt  # noqa: E402

torch.set_grad_enabled(False)
SUMMARIZE = ("Before we continue: summarize all the notes so far in at most 60 words. Copy every number, name "
             "and key exactly.")


def greedy(model, tok, ids: list[int], max_new: int) -> list[int]:
    stop = {tok.eos_token_id, tok.convert_tokens_to_ids("<|im_end|>")}
    out = model(input_ids=torch.tensor([ids]), use_cache=True)
    gen = []
    for _ in range(max_new):
        t = out.logits[0, -1].argmax().item()
        if t in stop:
            break
        gen.append(t)
        out = model(input_ids=torch.tensor([[t]]), past_key_values=out.past_key_values, use_cache=True)
    return gen


def attn_scores(model, ids: list[int], obs: int) -> torch.Tensor:
    """attention each position receives from the last obs positions, summed over layers and heads"""
    out = model(input_ids=torch.tensor([ids]), output_attentions=True, use_cache=False)
    sc = torch.zeros(len(ids))
    for a in out.attentions:                           # [1, heads, T, T]
        sc += a[0, :, -obs:, :].float().sum(dim=(0, 1))
    return sc


def run(model, tok, ctx: list[int], q: list[int], prefix_len: int, budget: int, summary_max: int, recent: int,
        log: list, policy: str = "summarize", keep: int = 64, obs: int = 32) -> str:
    """Stream ctx through a budget-limited cache with summarize (or hybrid) compactions, then answer q."""
    pre = ctx[:prefix_len]                          # pinned: system prompt + start of the user turn
    req = tok(f"<|im_end|>\n<|im_start|>user\n{SUMMARIZE}<|im_end|>\n<|im_start|>assistant\n",
              add_special_tokens=False).input_ids
    summary: list[int] = []
    body: list[int] = []                            # note tokens currently in the cache (after the summary)
    kept: list[int] = []                            # hybrid: attention-ranked old tokens, verbatim, in order
    later = tok(" Later notes:", add_special_tokens=False).input_ids
    head = lambda: summary + (kept + later if kept else [])
    for t in ctx[prefix_len:]:
        body.append(t)
        if len(pre) + len(head()) + len(body) >= budget:
            mem = pre + head() + body
            s = greedy(model, tok, mem + req, summary_max)
            if policy == "hybrid":                  # candidates: the kept tokens and the notes leaving the window
                sc = attn_scores(model, mem, obs)
                k0 = len(pre) + len(summary)
                cand = [(k0 + n, t_) for n, t_ in enumerate(kept)] + \
                       [(len(mem) - len(body) + n, t_) for n, t_ in enumerate(body[:-recent])]
                top = sorted(sorted(cand, key=lambda c: -float(sc[c[0]]))[:keep])
                kept = [t_ for _, t_ in top]
            summary = tok(" Summary of the earlier notes: " + tok.decode(s).strip() +
                          (" Excerpts:" if policy == "hybrid" else " Later notes:"), add_special_tokens=False).input_ids
            body = body[-recent:]
            log.append(tok.decode(s).strip())
    ans = greedy(model, tok, pre + head() + body + q, 10)
    return tok.decode(ans)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-0.5B-Instruct")
    ap.add_argument("--lengths", type=int, nargs="+", default=[2048, 4096])
    ap.add_argument("--budgets", type=int, nargs="+", default=[512, 1024])
    ap.add_argument("--depths", type=float, nargs="+", default=[0.1, 0.5, 0.9])
    ap.add_argument("--trials", type=int, default=2)
    ap.add_argument("--summary", type=int, default=96, help="max summary tokens")
    ap.add_argument("--recent", type=int, default=128, help="recent window kept verbatim")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--policy", choices=["summarize", "hybrid"], default="summarize")
    ap.add_argument("--keep", type=int, default=64, help="hybrid: old tokens kept by attention score")
    ap.add_argument("--out", default="experiments/results_compaction_summarize.jsonl")
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    tok = AutoTokenizer.from_pretrained(a.model)
    model = AutoModelForCausalLM.from_pretrained(a.model, dtype=torch.float32,
                                                 attn_implementation="eager" if a.policy == "hybrid" else None).eval()
    rng = random.Random(0)                          # same seed and draw order as compaction.py
    tally: dict[tuple, list[int]] = {}
    with open(a.out, "w") as fo:
        for L in a.lengths:
            for depth in a.depths:
                for trial in range(a.trials):
                    key = str(rng.randrange(10000, 99999))
                    ctx, q = build_prompt(tok, L, depth, key, rng)
                    ctx, q = ctx[0].tolist(), q[0].tolist()
                    prefix_len = len(tok(tok.apply_chat_template(
                        [{"role": "system", "content": "You are a helpful assistant with a perfect memory."},
                         {"role": "user", "content": "Read these notes carefully."}], tokenize=False)
                        .rsplit("<|im_end|>", 1)[0], add_special_tokens=False).input_ids)
                    for B in a.budgets:
                        t0 = time.time()
                        log: list[str] = []
                        ans = run(model, tok, ctx, q, prefix_len, B, a.summary, a.recent, log, a.policy, a.keep)
                        ok = key in ans
                        tally.setdefault((L, B), []).append(int(ok))
                        rec = dict(L=len(ctx), budget=B, depth=depth, policy=a.policy, model=a.model, key=key,
                                   answer=ans.strip(), correct=ok, compactions=len(log),
                                   key_in_last_summary=bool(log) and key in log[-1], last_summary=log[-1] if log else "")
                        fo.write(json.dumps(rec) + "\n"); fo.flush()
                        print(f"L={len(ctx)} B={B} depth={depth} trial={trial}: {len(log)} compactions, "
                              f"answer {ans.strip()!r} key {key} {'OK' if ok else 'miss'} ({time.time() - t0:.0f}s)",
                              flush=True)
    print(f"\n{'ctx':>6} {'budget':>7} {a.policy:>10}")
    for (L, B), v in sorted(tally.items()):
        print(f"{L:>6} {B:>7} {sum(v)}/{len(v)} ({100 * sum(v) / len(v):.0f}%)")


if __name__ == "__main__":
    main()
