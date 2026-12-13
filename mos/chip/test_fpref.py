"""fpref (token-by-token) vs HF NemotronH full-sequence forward on a random MOS-NanoH."""
import sys, os
import numpy as np, torch
sys.path.insert(0, "experiments/nano")
from nano_config import nano_config, KV_WINDOW
from transformers.models.nemotron_h import modeling_nemotron_h as nh
from mos.chip.fpref import Arch, Weights, State, step

torch.manual_seed(0)
c = nano_config(); m = nh.NemotronHForCausalLM(c).eval()
with torch.no_grad():
    for n, p in m.named_parameters():
        if "norm" in n: p.add_(0.3 * torch.randn_like(p))
    for l in m.model.layers:
        if l.block_type == "moe": l.mixer.gate.e_score_correction_bias.copy_(0.1 * torch.randn(4))
        if l.block_type == "moe": l.mixer.gate.weight.normal_(0, 0.3)
T = 48
x = torch.randint(0, 63, (1, T))
i = torch.arange(T); allow = (i[None, :] <= i[:, None]) & (i[:, None] - i[None, :] < KV_WINDOW)
mask = torch.zeros(T, T, ).masked_fill(~allow, float("-inf"))[None, None]
with torch.no_grad():
    ref = m(x, attention_mask=mask, logits_to_keep=0).logits[0].numpy()
sd = {k: v.numpy() for k, v in m.state_dict().items()}
A = Arch.from_hf(c, KV_WINDOW); W = Weights(sd.__getitem__, sd.keys()); st = State()
out = np.stack([step(A, W, st, int(t)) for t in x[0]])
err = np.abs(out - ref).max() / np.abs(ref).max()
print(A.pattern, "max rel err fpref vs HF:", err)
assert err < 1e-4
