"""Train MOS-NanoH (HF NemotronH architecture, ~366k params) on the local character corpus, on CPU.
Sliding-window attention (KV_WINDOW) to match the chip's KV cache; aux-loss-free expert balancing via
e_score_correction_bias (as in Nemotron 3 / DeepSeek-V3).
  .venv/bin/python experiments/nano/train_nano.py --minutes 40"""
import argparse, json, math, os, sys, time
import numpy as np
import torch
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nano_config import nano_config, KV_WINDOW
from transformers.models.nemotron_h import modeling_nemotron_h as nh
from safetensors.torch import save_file

HERE = os.path.dirname(os.path.abspath(__file__))


def window_mask(T, B):
    i = torch.arange(T)
    allow = (i[None, :] <= i[:, None]) & (i[:, None] - i[None, :] < KV_WINDOW)
    return torch.zeros(T, T).masked_fill(~allow, float("-inf"))[None, None].expand(B, 1, T, T)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=40)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--seq", type=int, default=128)
    ap.add_argument("--lr", type=float, default=4e-3)
    a = ap.parse_args()
    torch.manual_seed(0)
    torch.set_num_threads(4)
    tr = torch.from_numpy(np.load(os.path.join(HERE, "corpus.train.npy")).astype(np.int64))
    va = torch.from_numpy(np.load(os.path.join(HERE, "corpus.val.npy")).astype(np.int64))
    cfg = nano_config()
    m = nh.NemotronHForCausalLM(cfg)
    opt = torch.optim.AdamW(m.parameters(), lr=a.lr, betas=(0.9, 0.95), weight_decay=0.05)
    mask = window_mask(a.seq, a.batch)
    gates = [l.mixer.gate for l in m.model.layers if l.block_type == "moe"]
    counts = {id(g): torch.zeros(cfg.n_routed_experts) for g in gates}

    def hook(mod, inp, out):
        counts[id(mod)] += torch.bincount(out[2].flatten(), minlength=cfg.n_routed_experts).float()
    for g in gates:
        g.register_forward_hook(hook)

    def evaluate(n=16):
        m.eval(); tot = 0.0
        g = torch.Generator().manual_seed(1)
        with torch.no_grad():
            for _ in range(n):
                ix = torch.randint(0, len(va) - a.seq - 1, (a.batch,), generator=g)
                x = torch.stack([va[i:i + a.seq] for i in ix]); y = torch.stack([va[i + 1:i + a.seq + 1] for i in ix])
                lg = m(x, attention_mask=mask, logits_to_keep=0).logits
                tot += torch.nn.functional.cross_entropy(lg.reshape(-1, 64), y.reshape(-1)).item()
        m.train()
        return tot / n

    t0, step, log = time.time(), 0, []
    budget = a.minutes * 60
    est_steps = None
    while True:
        el = time.time() - t0
        if el > budget:
            break
        frac = el / budget
        lr = a.lr * min(1.0, (step + 1) / 200) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * frac)))
        for gp in opt.param_groups:
            gp["lr"] = lr
        ix = torch.randint(0, len(tr) - a.seq - 1, (a.batch,))
        x = torch.stack([tr[i:i + a.seq] for i in ix]); y = torch.stack([tr[i + 1:i + a.seq + 1] for i in ix])
        lg = m(x, attention_mask=mask, logits_to_keep=0).logits
        loss = torch.nn.functional.cross_entropy(lg.reshape(-1, 64), y.reshape(-1))
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0)
        opt.step()
        with torch.no_grad():                      # aux-loss-free balancing
            for g in gates:
                c = counts[id(g)]
                g.e_score_correction_bias += 1e-3 * torch.sign(c.mean() - c)
                counts[id(g)].zero_()
        step += 1
        if step % 100 == 0:
            vl = evaluate(4) if step % 500 == 0 else float("nan")
            print(f"step {step} {el/60:.1f}min lr {lr:.2e} loss {loss.item():.3f} val {vl:.3f}", flush=True)
            log.append((step, loss.item(), vl))
    vl = evaluate(32)
    print(f"final: {step} steps, val loss {vl:.4f} nats/char ({vl/math.log(2):.3f} bpc)")
    sd = {k: v.contiguous() for k, v in m.state_dict().items()}
    save_file(sd, os.path.join(HERE, "nano.safetensors"))
    cfg.save_pretrained(HERE)
    json.dump({"steps": step, "val_loss": vl, "log": log}, open(os.path.join(HERE, "train_log.json"), "w"))


if __name__ == "__main__":
    main()
