# Model-on-Silicon ASIC plan (rev 2: no external memory)

**Rev 2 changes:** dropped HBM/LPDDR/CXL completely. Both chips are pure model-on-silicon, like ChatJimmy (Taalas HC1):
weights are hardwired in mask ROM with constant-weight multipliers, and the KV cache lives only in on-die SRAM.

There are two chips in one family. They share the weight-compiler, RTL and verification flow.

| | **MOS-1M** (big) | **MOS-C** (small, compacting) |
|---|---|---|
| Goal | Full 1M-token context on the chip | Unlimited session length on a small die |
| Model | Qwen2.5-7B-Instruct-1M (real, trained to 1M), or a co-designed 8B hybrid | Llama-3.2-3B (or 1B) |
| KV on-die | 1M tokens, INT4 (~15 GB SRAM for Qwen-1M) | 32k-token budget, INT4 (~0.9 GB) |
| Long sessions | Fits natively | Hardware **Compaction Engine** |
| Size (est.) | ~4,000–7,000 mm² → 5–8 chiplets or wafer-scale | ~815 mm² (3B) / ~370 mm² (1B), one die |
| Decode (est.) | ~11.7k tok/s at 1M (Qwen), ~15.5k (hybrid) | ~12–14k tok/s averaged over a 1M-token session |
| 1M-token prompt ingest | ~19 s (Qwen), ~8 s (hybrid) | n/a: compacts as it goes |

These numbers come from `python3 perf_model.py all`. Every constant is an estimate tagged `EST` in the code.

---

## Shared architecture (both chips)

```
 token in ─► [embed ROM] ─► Layer 0 ─► Layer 1 ─► … ─► Layer N ─► [LM head ROM] ─► sampler ─► token out
                             │
             ┌───────────────┴──────────────────────────────┐
             │ Layer tile                                    │
             │  QKV / O / FFN : ROM-MAC arrays (weights are  │
             │                  constants in metal/ROM)       │
             │  Attention     : MAC lanes beside KV SRAM banks│
             │  KV SRAM banks : this layer's K,V (INT4+scales)│
             │  RoPE-on-read  : K stored un-rotated (see MOS-C)│
             └────────────────────────────────────────────────┘
```

- **Weights:** mask ROM or via-programmable ROM. Only 1–2 metal masks change per model, which keeps re-spins for new models
  cheap. Weights are 3–4 bit.
- **Spatial pipeline:** each layer has its own physical tile. A token flows through every layer once, and nothing is
  fetched from off-chip.
- **KV locality:** each layer's KV SRAM sits next to that layer's attention units. Bandwidth scales with capacity, because
  more banks give more ports. This is why decode speed stays almost flat even at 1M context.
- **Host link:** PCIe only, for tokens in and out and for session snapshots. There's no memory on the board.

## MOS-1M: the big chip

- **KV capacity:** 1M tokens × 28 layers × 4 KV heads × 128 dims × 2 (K,V) at INT4 ≈ **15 GB of SRAM**. That much SRAM is
  about 4,800 mm² at N6, which is 5–6× the area of the weights.
- **Attention units:** 8M INT4×FP8 MACs (~1,200 mm²) are spread over the SRAM banks. At 1M context, attention adds
  ~26 µs per token on top of the ~59 µs it takes the token to pass through all the weight layers.
- **Physical form:**
  - Option A: **8-chiplet module.** Each chiplet carries its layers' weights plus their KV SRAM. The chiplets are joined
    by a 2.5D interposer / UCIe die-to-die links. Each layer's data stays on its own chiplet, so only activations cross
    dies (~8 hops per token, well under 1 µs).
  - Option B: **wafer-scale**, Cerebras-style, with redundancy and harvesting for defects.
  - Option C (shrink): **3D-stacked SRAM** over logic with hybrid bonding, AMD V-Cache style. This is still on-die
    memory and could cut the footprint by about 2×.
- **Model choice:** **Qwen2.5-7B-Instruct-1M** is the real, open model already trained to 1M. The co-designed hybrid
  (5 local : 1 global layers) needs only 5.5 GB of KV and gets about 15.5k tok/s at 1M, but someone has to train it.
  Llama-3.1-8B is a poor fit: it needs 34 GB and a long-context fine-tune.
- **Watch-out, prefill:** reading a full 1M-token prompt takes ~8–19 s because attention cost grows with the square of
  the length. Chunked prefill, with tokens streamed back-to-back through the pipeline, is required.
- **Watch-out, sessions:** the SRAM holds **one** 1M-token session, or N sessions of 1M/N each. To switch sessions, the
  chip snapshots the KV to the host over PCIe 5/6 (~15 GB, which takes ~0.3 s).

## MOS-C: the small chip with the Compaction Engine

The die holds a fixed KV budget (default 32k tokens). When it fills, the **Compaction Engine (CE)** shrinks the cache in
place, so the session continues in the same context indefinitely.

**Hardware blocks:**
1. **Score accumulators.** Each KV slot gets a 16-bit counter for each layer. The counter adds up the attention
   probability that slot receives. The attention units already compute softmax, so this costs nothing extra. Total
   storage is about 2 MB.
2. **Slot indirection table.** This page table maps logical cache positions to physical SRAM slots. Evicting a token
   only touches the table and a free-list, so no data has to move.
3. **RoPE-on-read.** K is stored *before* rotary position encoding is applied. A small rotary unit in each attention lane
   applies positions at read time, based on each token's position in the compacted cache. As a result, a session can
   run for millions of tokens without positions going past what the model was trained on. This is the StreamingLLM
   insight, built into hardware.
4. **Policy sequencer.** This is a microcoded engine with four modes:
   - **evict:** keep the first few "sink" tokens, the most recent window (e.g. 4k), and the highest-scoring tokens for
     each head (H2O/SnapKV style), down to `keep_frac` of the budget. Cost is about 1 SRAM sweep, under 1 ms.
   - **merge:** instead of dropping low-score neighbouring tokens, average their K/V weighted by score. A `+log(count)`
     bias is added to the attention logit of each merged slot. This keeps more information than evict for ~1.5× the
     cost.
   - **summarize:** the sequencer injects a hidden "summarize the conversation so far" prompt. The model writes a
     summary of about 2k tokens, then the KV is reset to [summary + the last 4k tokens], which are re-read. Cost is about
     0.2 s per compaction.
   - **hybrid (default):** evict/merge every time the cache fills, and summarize every 4th time. Recent detail is kept
     exactly, and older history survives in summary form.
5. **Session snapshot.** The compacted KV (~0.9 GB) can be saved to the host over PCIe in about 20 ms and restored the
   same way. This lets the "same session" survive power-off or switching between users, without any memory on the
   board.

**Simulated 1M-token session on Llama-3.2-3B with a 32k budget:**

| Mode | Compactions | Overhead | Avg tok/s |
|---|---:|---:|---:|
| evict | 60 | under 1 ms | ~12,500 |
| merge | 60 | ~1 ms | ~12,500 |
| summarize | 37 | ~6.7 s | ~11,100 |
| hybrid | 52 | ~2.3 s | ~12,000 |

Speed isn't the hard part: compaction costs almost nothing. **The open question is answer quality**, meaning what the
model still remembers after many compactions. That's why Stage 1 below has to measure it before any policy is fixed in
silicon. Keep the policy **microcoded rather than hardwired** so it can be tuned after tape-out.

---

## Revised stages

| Stage | What | Needs |
|---|---|---|
| **0** ✅ | Perf / area model (`perf_model.py`) | Python only |
| **1** 🟡 | Quality co-design in PyTorch (`experiments/compaction.py` running; first result: attention-only eviction loses facts → summarize + pinning): (a) Qwen-1M with INT4 KV on RULER / needle tests at 128k–1M, (b) compaction policies (evict / merge / summarize / hybrid + RoPE-on-read) on long multi-session chat benchmarks (LoCoMo, LongBench, multi-needle), (c) a bit-exact integer golden model | PyTorch, plus a GPU (rent one) for the 1M-context runs. A 1B/3B model on CPU works for the compaction experiments |
| **2** 🟡 | Microarchitecture spec (`ARCH.md` v0): layer tile, attention lanes, CE blocks, chiplet partition for MOS-1M | Docs + perf model |
| **3** 🟡 | RTL on a toy model (~50M params): `mos/weights2rtl.py` ✅ (rom + const matvec, bit-exact) (weights → ROM/const-MAC RTL), attention lane, **Compaction Engine**, verified bit-exact against the golden model | Verilator, cocotb, Yosys |
| **4** | FPGA prototype of a scaled-down MOS-C: toy model, 2–4k KV budget in BRAM/URAM, live chat running through many compactions | AMD/Intel FPGA dev board (no HBM needed now) |
| **5** | Open-PDK test chip: one layer tile + KV bank + CE | Tiny Tapeout / IHP / GF180 shuttle |
| **6a** | MOS-C production: one ~370–815 mm² die at N6 | Funded team, ~$30–60M |
| **6b** | MOS-1M production: chiplets / wafer-scale + advanced packaging | ~$150M+ |

**Recommended order:** build MOS-C first. It's one die, it reuses every block MOS-1M needs, and it proves out the
Compaction Engine. MOS-1M is MOS-C's layer tile with a much bigger KV array and no compaction.

## Tools (unchanged except for memory)
- **ML:** PyTorch, HF Transformers, lm-eval-harness, RULER, LongBench, LoCoMo.
- **RTL and verification:** SystemVerilog, Verilator, cocotb, Yosys.
- **FPGA:** Vivado or Quartus.
- **Open silicon:** OpenROAD/LibreLane, KLayout, Magic, plus the SKY130 / GF180 / IHP PDKs.
- **Commercial:** Synopsys/Cadence flows, a TSMC N6 PDK plus SRAM and ROM compilers.
- **MOS-1M only:** UCIe die-to-die IP, CoWoS or a wafer-scale integration partner.
- **Removed:** HBM PHY/controller and CXL IP are no longer needed.

---
## Scale-up study: MOS-32B-1M (Dec 2026)
This study asks what it would take to fit a 32B model with a 1M-token on-die context at ≥15k tok/s. The full report
is in `docs/MOS-32B-1M.md`; reproduce the numbers with `python3 perf_model.py scale`.
- A dense 32B model is infeasible: it needs 68.7 GB of KV.
- A hybrid (3 DeltaNet : 1 attention) 32B needs 17.2 GB of KV, about 8–10 reticle dies, about 1 kW per user, and
  about $150–300M of NRE.
