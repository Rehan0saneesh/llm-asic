"""Train MOS-NanoH (HF NemotronH architecture; size presets in nano_config.py) on the local character corpus, on CPU.
Sliding-window attention (KV_WINDOW) to match the chip's KV cache; aux-loss-free expert balancing via
e_score_correction_bias (as in Nemotron 3 / DeepSeek-V3).
  .venv/bin/python experiments/nano/train_nano.py --minutes 40 [--preset s98k] [--out experiments/nano]
QAT fine-tune (int4 chip weight format):
  .venv/bin/python experiments/nano/train_nano.py --init experiments/nano/fp --qat --minutes 20 --lr 1e-3"""
import argparse, json, math, os, sys, time
import numpy as np
import torch
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nano_config import nano_config, KV_WINDOW, PRESETS, DEFAULT_PRESET
from transformers.models.nemotron_h import modeling_nemotron_h as nh
from safetensors.torch import save_file, load_file
import torch.nn.utils.parametrize as P
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from mos.numerics import W_MIN, W_MAX, K_MAX  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


class FakeQuant(torch.nn.Module):
    """mos.numerics.quantize_weights_grouped in torch (int4 q, 8-bit group multiplier k per GS input columns, per-row
    s_unit) with a straight-through gradient. Rows = all leading dims (experts are [E, out, in])."""
    def __init__(self, gs=32):
        super().__init__()
        self.gs = gs

    def forward(self, w):
        w2 = w.reshape(-1, w.shape[-1])
        with torch.no_grad():
            wg = w2.reshape(w2.shape[0], -1, self.gs)
            gmax = wg.abs().amax(2)
            rmax = gmax.amax(1).clamp_min(1e-30)
            s_unit = rmax / W_MAX / K_MAX
            k = torch.ceil(gmax / rmax[:, None] * K_MAX).clamp(1, K_MAX)
            sc = (k * s_unit[:, None])[:, :, None]
            deq = (torch.round(wg / sc).clamp(W_MIN, W_MAX) * sc).reshape(w2.shape)
        return (w2 + (deq - w2).detach()).reshape(w.shape)


def qat_params(m):
    """(module, name) of every weight the chip compiler quantizes (mos/chip/compile_chip.py tensor()/embed_tensor())."""
    out = []
    for mn, mod in m.named_modules():
        for pn, p in mod.named_parameters(recurse=False):
            if p.dim() >= 2 and "conv1d" not in mn:
                out.append((mod, pn))
    return out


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
    ap.add_argument("--preset", default=DEFAULT_PRESET, choices=sorted(PRESETS))
    ap.add_argument("--out", default=HERE)
    ap.add_argument("--init", help="start from DIR/nano.safetensors (e.g. for --qat fine-tuning)")
    ap.add_argument("--qat", action="store_true", help="int4 grouped fake-quant (chip weight format) on all matrices")
    ap.add_argument("--warmup", type=int, default=200)
    a = ap.parse_args()
    torch.manual_seed(0)
    torch.set_num_threads(4)
    tr = torch.from_numpy(np.load(os.path.join(HERE, "corpus.train.npy")).astype(np.int64))
    va = torch.from_numpy(np.load(os.path.join(HERE, "corpus.val.npy")).astype(np.int64))
    cfg = nano_config(a.preset)
    os.makedirs(a.out, exist_ok=True)
    m = nh.NemotronHForCausalLM(cfg)
    if a.init:
        m.load_state_dict(load_file(os.path.join(a.init, "nano.safetensors")))
    qp = qat_params(m) if a.qat else []
    for mod, pn in qp:
        P.register_parametrization(mod, pn, FakeQuant())
    nmat = sum(p.numel() for n, p in m.named_parameters() if p.dim() >= 2)
    if qp:
        print(f"QAT on {len(qp)} weight tensors", flush=True)
    print(f"preset {a.preset}: {sum(p.numel() for p in m.parameters())} params, {nmat} in matrices", flush=True)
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
        lr = a.lr * min(1.0, (step + 1) / a.warmup) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * frac)))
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
    for mod, pn in qp:                             # save the float latent weights; the compiler re-quantizes them
        P.remove_parametrizations(mod, pn, leave_parametrized=False)
    print(f"final: {step} steps, val loss {vl:.4f} nats/char ({vl/math.log(2):.3f} bpc)")
    sd = {k: v.contiguous() for k, v in m.state_dict().items()}
    save_file(sd, os.path.join(a.out, "nano.safetensors"))
    cfg.save_pretrained(a.out)
    json.dump({"steps": step, "val_loss": vl, "log": log}, open(os.path.join(a.out, "train_log.json"), "w"))


if __name__ == "__main__":
    main()
