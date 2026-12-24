# MoS microarchitecture spec (v0)

This is the block-level architecture shared by **MOS-C** (small, compacting) and **MOS-1M** (big). Each block has a
bit-exact golden model in `mos/` and generated RTL in `rtl/`. Status markers: ✅ built and verified · 🟡 specified ·
⬜ not started.

## 1. Numerics ✅ (`mos/numerics.py`)

| Tensor | Format | Notes |
|---|---|---|
| Weights | INT4 + hardwired UINT8 multiplier `k` per 64 input columns, plus a per-row unit scale (`w = q·k·s_unit`) | `s_unit` folds into the requant constant. Measured on Nemotron 3 Nano: one scale per row raised perplexity +56%; per-64 groups give +4.6% (§9) |
| Activations | INT8 symmetric, **static** per-tensor scale | Static scale means every requant factor is a compile-time constant |
| Accumulators | sized exactly by the generator (`acc_bound`) | 15 bits for IN=16, 17 bits for IN=64 |
| Requant | `sat8((acc·M + 2^(SH−1)) >>> SH)`, M is 16 bits, SH is 6 bits | M and SH are **hardwired per row**: a constant multiply, no stored scales |
| Residual stream | INT16 | 🟡 keeps precision across 20–30 residual adds |
| KV cache | INT4 with per-block FP8 scale | 🟡 |
| Softmax | base-2 exponent from a 256-entry ROM plus an online (Flash-style) running max and sum | 🟡 |

**Constant folding across ops: measured to be harmful for RMSNorm γ.** Folding γ into the next matrix's columns
looks free, but on Nemotron 3 Nano it **breaks quantization**. The Mamba gated-norm γ has entries near 1e-6 on
channels that carry large activations. Folding makes those weight columns near zero, quantization then adds
ordinary-size noise to them, and the large activations amplify it. Folded INT8 gave 42% output error on one layer,
against 0.6% unfolded. **γ therefore stays in the norm unit** as hardwired per-channel constants (one multiplier per
lane). Folding remains fine for scalars such as the `1/√d` attention scale.

## 2. Layer tile

```
 resid(INT16) ─► RMSNorm ─► QKV ROM-MAC ─► RoPE ─┬─► Q ─────────────┐
                                                 └─► K,V ─► KV bank ─┤ (RoPE-on-read: K stored pre-rotation)
                                                                     ▼
                                    score accum ◄── Attention lanes (QK·, online softmax, ·V)
                                     (for CE)                        │
 resid ◄─ + ◄─ O ROM-MAC ◄───────────────────────────────────────────┘
   │
   └─► RMSNorm ─► gate/up ROM-MAC ─► SiLU LUT ⊙ ─► down ROM-MAC ─► + ─► next layer
```

| Block | Implementation | Status |
|---|---|---|
| Matvec (Q, K, V, O, gate, up, down, LM head) | `weights2rtl.py`: **rom** style (mask ROM + shared MAC lanes) or **const** style (CSD shift-add network) | ✅ both styles bit-exact in Verilator |
| RMSNorm | Σx² accumulate, rsqrt from a 256-entry ROM plus 1 Newton step, γ folded into the next matvec | 🟡 |
| SiLU | 256-entry ROM indexed by the INT8 input. This is **exact**, because the input scale is static | 🟡 |
| RoPE | two-level cos/sin tables (pos = hi·256 + lo, angle addition takes 4 multiplies). Covers 1M positions in ~64 KB instead of 128 MB | 🟡 |
| Attention lane | INT8 Q × INT4 K dot product, base-2 online softmax, P × V accumulate. One lane per KV bank | 🟡 |
| Residual add | INT16 saturating | 🟡 |
| Sampler | argmax plus optional top-k with a 16-bit LFSR | ⬜ |

## 3. Weight storage: rom vs const

`weights2rtl` emits two styles with an identical interface. The trade-off between them is the central MoS design choice.

- **rom:** weights are a hardwired ROM, here a case table that maps to a mask- or via-programmable ROM macro in
  silicon. `LANES` shared MACs stream the ROM. Takes OUT·IN/LANES cycles. This is the HC1-style dense option.
- **const:** every weight becomes canonical-signed-digit shift-adds wired into an adder tree. One cycle per matvec, but
  area grows with the number of nonzero weight digits.

Measured (Yosys generic CMOS estimate; transistors per weight):

| Unit | Cycles/matvec | Transistors | Transistors/weight | Throughput per transistor (relative) |
|---|---:|---:|---:|---:|
| const 16×16 | 1 | 228,694 | 893 | 1.0× |
| rom 16×16, 4 lanes | 65 | 31,778 | 124 | 0.11× |
| const 64×64 | 1 | 2,185,382 | 534 | 1.0× |
| rom 64×64, 8 lanes | 513 | 87,660 | **21** | 0.05× |
| rom 64×64, 16 lanes | 257 | 103,360 | 25 | 0.08× |

All five units are bit-exact over 200 vectors and `-Wall` lint-clean. Synthesis: Yosys `synth -noabc`, then `abc -fast`.
Full ABC on const 64×64 ran over 38 minutes without finishing.

**What the numbers say:**
- **const** gives ~10–20× more throughput per transistor, but costs **500–900 transistors per weight**. For an 8B model,
  that's about 4 trillion transistors. HC1 does it with **~6.6 transistors per weight** (53B transistors for 8B weights).
  At LLM scale, the binding limit is **how many weights fit**, not raw throughput.
- **rom** cost per weight *falls* as matrices grow (124 → 21), because the MAC lanes are shared and the ROM grows only
  about linearly. Real mask/via ROM is about 1 device per bit (~4 per INT4 weight). The ROM synthesized into logic here
  is the pessimistic case.

**Decision:** use **rom** style for every large matrix (QKV/O/FFN/LM head), with LANES sized to balance the pipeline.
Keep **const** only for tiny, latency-critical blocks. The next step for the rom path is a real **ROM macro model**:
generate a bit-array plus a decoder netlist instead of a case table, so area estimates stop going through logic
synthesis.

## 4. Pipeline and scheduling 🟡
- Each layer is a physical tile. Matvec throughput per tile is set by `LANES`. Size LANES so every tile takes the same
  number of cycles per token; that makes the pipeline balanced.
- Single-user decode latency is about the sum of tile latencies (≈ 59 µs for HC1-class at 17k tok/s).
- Multi-user throughput comes from keeping up to N_layers tokens from different sessions in flight, one per tile.
  Each session's KV stays in its layer's banks.

## 5. KV banks and slot table 🟡
- Each layer has one bank group per KV head. A slot holds K (pre-RoPE, INT4) and V (INT4) for one token, plus a 16-bit
  score counter.
- The **slot table** maps logical position to physical slot. It holds the free-list for the Compaction Engine (CE) and
  the compact position that RoPE-on-read uses.

## 6. Compaction Engine (MOS-C)

**Stage 1 result (`experiments/compaction.py`, Qwen2.5-0.5B, passkey test):**

| Test | Result |
|---|---|
| Mechanics check: compacting with budget = full length | ✅ reproduces the uncompacted answer exactly, for every policy and both position modes |
| Recent / evict / merge at a budget of 256 of 960 tokens | ❌ the passkey is lost |
| Evict at a budget of 512 of 960 tokens | ❌ the passkey is lost |

Query-agnostic attention scores (the chip can't know the future question) drop most of the needle's KV slots. In many
layers the needle's slots are dropped entirely.

**Implication for the hardware:** attention-score eviction **alone** is not enough to keep facts across compactions.
The CE design changes accordingly:
1. **Summarize is the primary policy, not a fallback.** The model itself decides what matters and writes it into new
   tokens. This costs about 0.2 s per compaction (see `perf_model.py`).
2. **Pinned slots.** The slot table gets a *pin* bit. Tokens the model flags (special "remember" tokens or tool output)
   and tokens the host flags (the system prompt) are never evicted.
3. **Eviction/merge is only for low-value tokens** (filler, already-summarized spans), used between summaries to delay
   the next one.
4. **The policy stays in microcode.** Results depend on the model, so it must be tunable after tape-out.

**Full run** (2k and 4k contexts, budgets of 512 and 1024, needle at 10%, 50% and 90% depth, 2 trials each;
`experiments/results_compaction.*`):

| Needle depth | recent | evict | merge |
|---|---:|---:|---:|
| 10% (early) | 0/16 | 0/16 | 0/16 |
| 50% (middle) | 4/16 | 0/16 | 0/16 |
| 90% (recent) | 16/16 | 14/16 | 12/16 |

The full-context baseline got 12/12.

- **Every eviction/merge policy keeps only recent facts.** Attention-score selection did no better than plain
  recency, and sometimes worse. Without knowing the future question, the scores don't identify which tokens hold facts.
- **`keep` and `reindex` positions gave identical accuracy in every cell.** RoPE-on-read re-indexing costs no accuracy
  in this test, so the hardware choice that allows unbounded sessions is supported.
- The CE redesign above is confirmed: summarize plus pinning carries long-term memory, and eviction only manages the
  recent window.

**Summarize and hybrid, across repeated compactions** (`experiments/compaction_summarize.py`): the model rewrites
its own notes into a summary each time the budget fills; *hybrid* also keeps the top-64 attention-scored old tokens
verbatim after the summary. Needle found (trials):

| Model, policy | 2k ctx, budget 512 | 2k, 1024 | 4k, 512 | 4k, 1024 | Where found |
|---|---:|---:|---:|---:|---|
| Qwen2.5-0.5B, summarize | 1/3 | 1/3 | 0/3 | 1/3 | 90% depth only |
| Qwen2.5-0.5B, hybrid | 2/6 | 1/6 | 0/6 | 0/6 | 90% depth only |
| Qwen2.5-1.5B, summarize | 3/6 | – | – | – | 10%: 1/2, 50%: 0/2, 90%: 2/2 |
| Qwen2.5-1.5B, hybrid | 3/6 | – | – | – | same trials as summarize |

- A larger model is the first thing to carry an early fact through 6–8 compactions (1.5B, depth 10%); the 0.5B model
  never does, under either policy. Model capacity matters more than the policy.
- Hybrid's attention-scored excerpts added nothing: same hits as summarize at 1.5B, and at 0.5B no early or middle
  hits. This repeats the eviction result: query-agnostic scores don't find the fact.
- Middle-depth facts are lost by every policy and model tested (0 of 20 trials): they get summarized away before the
  question.

**Stage 3 (Compaction Engine RTL) deferred.** The tests do not yet support a policy worth fixing in hardware: the
working ingredient is the model writing summaries (already just inference, no new unit), and attention-score
selection, the part a CE would accelerate, does not help. The slot table and pin bits (§5) stay in the design; the
policy stays in microcode. Next, on a GPU machine: 3–7B models, model-flagged pins ("remember" tokens) and an INT4
KV cache, before any CE RTL.

## 7. Verification flow ✅ (for matvec)
`.venv/bin/python rtl/test_matvec.py` does three things:
1. Generates RTL from quantized weights.
2. Simulates it in Verilator and checks it bit-exact against `mos/numerics.py` (random vectors plus saturation
   extremes).
3. Synthesizes it with Yosys and reports transistor estimates.

Generated RTL is restricted to the SystemVerilog subset that both Verilator (`-Wall` clean) and Yosys's native parser
accept.

## 8. Shared attention fabric (decision, from the MOS-32B-1M study)
At long context, attention MACs exceed weight MACs: 6.4× at 1M for a 32B hybrid model. A token visits layers one at
a time, so **the KV cache for every attention layer is striped across all SRAM banks**, and a single **shared
attention fabric** serves whichever layer is active. That's about 6.2M MACs, versus about 99M if each layer had its
own units, and every layer gets the whole chip's SRAM bandwidth. Layer tiles keep only their ROM-MAC projections.
See `docs/MOS-32B-1M.md`.

## 9. First real model: Nemotron 3 Nano 30B-A3B ✅ compiled (`docs/NEMOTRON-ON-MOS.md`)
- **Compiled image:** the full model is compiled into mask-ROM contents on two 80 Gbit weight dies:
  `mos/compile_model.py`, image on the SD card at `/mnt/sdcard/models/nemotron3-nano-mos-rom-g64/`. The image is
  verified bit-exact against the checkpoint.
- **Weight format, set by measurement:** INT4 plus a hardwired **UINT8 multiplier per 64 input columns**. On a full
  52-layer run it costs +4.6% perplexity, against +56% for one scale per row.
  - The RTL is `weights2rtl.gen_rom_grouped`; the golden model is `numerics.matvec_grouped`.
  - Hardware cost: +0.125 bits per weight, plus one 8-bit multiply per 64 MACs.
- **No RMSNorm γ folding** (§1): γ stays as per-channel constants in the norm unit.
- **The requant step is pipelined by one stage,** because the grouped core missed 400 MHz without it (−475 → +415 ps
  slack on ASAP7).
- **Real-weight tiles** use calibrated hardwired M/SH and are bit-exact in Verilator. The 16×16 core is laid out to an
  ASAP7 GDS that meets 400 MHz.

## 10. Full chip in Verilog: generic RTL, Nemotron config, SKY130 mini-model ✅ RTL / 🟡 P&R (`docs/MOS-CHIP.md`)
- `rtl/chip/` is one process-independent microcoded full-chip RTL. It has matvec, vector/norm, conv, Mamba-2 SSM,
  attention and MoE-router units, and `mos_chip.sv` is the top.
- **Nemotron 3 Nano configuration:** bit-exact vs the golden executor (`mos/chip/isa.py`) in Verilator with the real
  SD-card weights. This is the 2 nm hand-off package.
- **MOS-NanoH:** a 366k-param model with Nemotron's architecture, hardened on SKY130 as a Caravel user project
  (`rtl/chip/sky130/`, `rtl/chip/caravel/`).
