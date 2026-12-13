# MOS-32B-1M: what a 32B, 1M-context model-on-silicon chip at ≥15k tok/s would take

**Status:** research study (Dec 2026). Every figure here comes from `python3 perf_model.py scale` unless it's marked
as a source. The constants are estimates, documented in `ScaleCfg` in `perf_model.py`.
**Constraint carried from earlier design work:** no external DRAM/HBM. Weights are hardwired (ChatJimmy / Taalas HC1
style) and the KV cache lives on-die.

## TL;DR
- **It's physically possible, but only with the right model.**
  - A dense 32B model needs **68.7 GB** of on-die KV at 1M context. That's more SRAM than an entire Cerebras WSE-3
    wafer (44 GB), so it isn't buildable.
  - A **hybrid linear-attention** 32B (3 Gated-DeltaNet layers to 1 softmax-attention layer, Qwen3.5-style) needs
    **17.2 GB**, which fits in about **8–10 reticle-size dies** (~6,500–9,000 mm² at N3).
- **At 1M context, attention is the real work, not the weights.**
  - Per token there are 32 G weight MACs and **206 G attention MACs** (6.4× more).
  - Hardwiring the weights, which is the Taalas trick, only speeds up about 1/7 of the job.
  - The other 6/7 needs a **shared attention fabric** (~6.2M MACs) reading KV striped across every SRAM bank on the
    chip at ~0.5 PB/s.
- **Speed vs HC1:** to reach 15k tok/s, each layer has to go **3.5× faster than HC1's**, delivering 7× HC1's weight
  MAC rate to one user. Half the 66.7 µs token budget goes to attention.
- **Cost:**
  - Power for one user is about **1 kW**, dominated by attention MACs and SRAM leakage.
  - Each unit costs roughly **$14–16k** in silicon plus package.
  - Masks cost about **$33–38M**, and total NRE is about **$150–300M** over **2.5–3.5 years**.
  - This is a funded-company project. This repo can carry it only as far as test chips.
- **Biggest open risk:** no open ~32B model is *confirmed* to work at 1M context today. The model has to be picked,
  extended and validated before anything is cast in metal.

## 1. Model choice decides feasibility

| | Dense 32B (Qwen3-32B-like) | **32B hybrid (target)** | Qwen3.5-27B (real reference) |
|---|---:|---:|---:|
| Attention layers | 64 of 64 (8 KV heads × 128) | 16 of 64 (4 KV heads × 256) | 16 of 64 |
| KV @1M, INT4 | **68.7 GB** | **17.2 GB** (12.9 GB at 3-bit) | 17.2 GB |
| Linear-attention state | none | ~75 MB | ~75 MB |
| Attention MACs/token @1M | 1,100 G (33.5× weights) | 206 G (6.4×) | 206 G (7.6×) |
| Total silicon (N3) | 21,000–23,600 mm² (25–27 reticles) | **6,500–9,000 mm² (8–10)** | 6,300–8,400 mm² (7–10) |
| Power, 1 user | ~4.9 kW | **~1.0 kW** | ~1.0 kW |
| Trained context | 128k (YaRN) | 1M (hypothetical) | **262k documented; 1M not confirmed** |

The hybrid's DeltaNet layers keep a fixed-size recurrent state instead of a KV cache, so only 1 in 4 layers stores
per-token KV. That single architectural choice cuts SRAM by 4× and attention compute by 5×.

**Model options, in order of preference:**
- Extend Qwen3.5-27B (or a successor) to 1M using YaRN plus long-context fine-tuning, then validate with RULER and
  needle tests.
- Co-train a 32B hybrid model directly for 1M context.
- Other published 1M-context hybrids are a different size class: MiniMax-M1 (456B MoE) and MiniCPM-SALA (9B).

## 2. Architecture (extends `ARCH.md`)
```
 PCIe ─► embed ─► [ L0 ─► L1 ─► … ─► L63 ] ─► LM head ─► sampler ─► token
                     │ each layer tile: ROM-MAC (hardwired weights, rom style from mos/weights2rtl.py)
                     │ 48 DeltaNet tiles: + small recurrent-state SRAM (75 MB total)
                     │ 16 attention tiles: Q/K/V/O ROM-MACs, NO private attention units
                     ▼
     ┌─────────── SHARED ATTENTION FABRIC (~6.2 M INT4×INT8 MACs, ~190 mm²) ───────────┐
     │  KV for ALL 16 attention layers striped across ALL SRAM banks (17.2 GB, ~4.2 PB/s) │
     │  The active layer's Q is broadcast. Every bank scores its keys (online softmax),   │
     │  then the partial sums reduce to the layer tile.                                   │
     └──────────────────────────────────────────────────────────────────────────────────┘
```
- **Why shared:** a single user's token visits layers one at a time, so only one attention layer is active at any
  moment. Private units per layer would need about **99M MACs**; a shared fabric needs about **6.2M**. Striping KV
  across all banks gives each layer the whole chip's SRAM bandwidth.
- **Latency budget, 66.7 µs/token:** 50% goes to attention and 50% to 64 weight layers at about **521 ns each**,
  versus ~1.84 µs per layer on HC1.
- **Weight-tile throughput:** about 960 TMAC/s to one user, which is 7× HC1. That needs more parallel ROM-MAC lanes
  per layer, partly offset by the N3 clock gain (~1.3×).
- **Batching:** while one user's token is in the attention fabric, the weight tiles serve other users' tokens. So
  aggregate throughput across users is far higher than 15k tok/s.
- **Prefill:** reading in a 1M-token prompt takes **about 18 s**, because attention work grows with the square of the
  length. Chunked prefill is required, and it should be streamed while the user types.
- **Die partition (example):**
  - 2–5 **weight dies:** layer tiles. They share one base design and differ only in metal masks.
  - ~7 **SRAM + attention-fabric dies:** one design, replicated.
  - All of them sit on a CoWoS-L-class interposer with UCIe die-to-die links. Alternatively, SRAM dies can be 3D
    stacked on logic with SoIC hybrid bonding (6 µm pitch today), which roughly halves the footprint.

**Sensitivity (32B hybrid; `perf_model.py scale --model mos32b_hybrid …`):**

| Change | Total silicon | Attention fabric | 1M prefill | Power, 1 user |
|---|---:|---:|---:|---:|
| Baseline (INT4 KV, 50% budget to attention, 15k tok/s) | 6,467–8,952 mm² | 6.2M MACs | 18.0 s | ~1,049 W |
| 3-bit KV | 5,322–7,806 mm² | 6.2M | 18.0 s | ~948 W |
| 70% budget to attention | 6,414–8,899 mm² | 4.4M | 24.8 s | ~1,049 W |
| 256k context instead of 1M | 2,892–5,377 mm² | 1.5M | 4.5 s | ~281 W |
| 30k tok/s target | 6,653–9,137 mm² | 12.4M | 9.0 s | ~1,754 W |

**Takeaway:** context length drives size and power. At 256k context the chip shrinks to 3–6 reticles and about 280 W.

## 3. Every step to fabricate it

| # | Step | What it involves | Tools / partners | Repo status |
|---|---|---|---|---|
| 0 | Spec and modelling | Speed, area, power and cost model; pick targets | Python | ✅ `perf_model.py scale` |
| 1 | Model co-design | Pick or train the hybrid ~32B; extend to 1M (YaRN + long-context SFT); quantization-aware training for 4-bit weights and 3–4-bit KV; RULER/needle at 1M; **freeze the weights** | GPU cluster (100s of GPUs), PyTorch | ⬜ compaction experiments only (`experiments/`) |
| 2 | Architecture | Layer tiles, ROM-MAC, DeltaNet state unit, shared attention fabric with striped KV, die partition, UCIe, PCIe, sampler | perf model, spec docs | 🟡 `ARCH.md` |
| 3 | RTL + golden model | Every block bit-exact against an integer golden model; generator-driven (`weights2rtl`) | SystemVerilog, Verilator, cocotb | 🟡 matvec ✅; DeltaNet, softmax, attention ⬜ |
| 4 | System verification | Token-exact simulation of a scaled-down model, emulation, FPGA prototype measuring real tok/s | Verilator, Palladium/ZeBu, Alveo/Agilex FPGA | ⬜ |
| 5 | Test chips | (a) open-PDK block, (b) MPW shuttle at N6/N3 to characterise ROM-MAC, SRAM macros and UCIe | Tiny Tapeout; TSMC CyberShuttle | ✅ (a) ready in `~/tt-mos-matvec`; (b) ⬜ |
| 6 | Physical design per die | Floorplan, P&R, CTS, timing/IR/EM signoff, DRC/LVS, **DFT** (scan; MBIST with redundancy and repair for 17 GB of SRAM), mask-ROM compiler | Synopsys/Cadence flows, TSMC N3 PDK (NDA), SRAM and ROM compilers, UCIe IP | ⬜ (open-flow practice on ASAP7 ✅) |
| 7 | Package and system | CoWoS-L or SoIC, kW power delivery, liquid cooling, board, PCIe host | TSMC CoWoS/SoIC or OSAT (ASE, Amkor) | ⬜ |
| 8 | Tapeout | Base layers once; per-model **metal-only masks** for the weight dies; risk wafers | TSMC | ⬜ |
| 9 | Bring-up and production | ATE test, known-good-die, binning, driver and inference server, field updates, respins for new models | ATE (Advantest/Teradyne), software stack | ⬜ |

## 4. Cost and schedule (rough; public 2026 price estimates)

| Item | Estimate |
|---|---|
| N3 wafer | ~$17–22k ($20k used). N2 is ~$22–33k |
| Die (~800 mm²) | 64 per wafer, ~45% yield at D0 = 0.1/cm², **~$695 per good die** |
| Unit (8–12 dies + CoWoS-L-class package) | **~$14–16k** |
| Masks | 2 base sets (~$15M each) plus metal-only sets per weight die: **~$33–38M** |
| NRE (team of ~100–200, EDA, IP, packaging development, test chips) | **~$150–300M**, **2.5–3.5 years** |
| Reference point | Taalas: $219M raised in total; HC1 reportedly cost ~$30M to build; HC2 (frontier model across multiple chips, FP4) targeted for late 2026/2027 |

## 5. Risks
1. **The model:** no open ~32B model is confirmed at 1M today, and the weights are frozen into metal.
2. **Attention, not weights, is the bottleneck at 1M.** Hardwiring the weights helps only about 1/7 of the job.
3. **17 GB of on-die SRAM** means multi-die or wafer-scale integration, with MBIST, repair and yield to match. Leakage
   alone is about 350 W (estimate).
4. **Prefill:** a 1M-token prompt takes about 18 s.
5. **Money and access:** an N3 PDK, CoWoS capacity and $150M+ are needed. This repo can carry the project through
   step 5a; steps 5b–9 need a funded company.

## 6. Reproduce
```
python3 perf_model.py scale                                  # three candidates at 1M, 15k tok/s
python3 perf_model.py scale --model mos32b_hybrid --kv-bits 3 --attn-frac 0.7 --ctx 262144 --target-tok-s 20000
```

## Sources
- Taalas HC1 and roadmap: [heise](https://heise.de/-11185112),
  [NextPlatform](https://www.nextplatform.com/2026/02/19/taalas-etches-ai-models-onto-transistors-to-rocket-boost-inference/4092140),
  [SiliconAngle](https://siliconangle.com/2026/02/19/taalas-raises-169m-funding-develop-model-specific-ai-chips/),
  [CNX Software](https://www.cnx-software.com/2026/02/22/taalas-hc1-hardwired-llama-3-1-8b-ai-accelerator-delivers-up-to-17000-tokens-s/?amp=1&noamp=mobile)
- Qwen3.5-27B architecture: [APXML](https://apxml.com/models/qwen35-27b),
  [HF Transformers Qwen3.5](https://huggingface.co/docs/transformers/model_doc/qwen3_5)
- Hybrid 1M-context models: [MiniMax-M1](https://www.minimax.io/news/minimaxm1),
  [MiniCPM-SALA](https://arxiv.org/html/2602.11761v1)
- SRAM density N3/N2: [Tom's Hardware](https://www.tomshardware.com/tech-industry/sram-scaling-isnt-dead-after-all-tsmcs-2nm-process-tech-claims-major-improvements)
- Wafer and mask cost: [SiliconAnalysts N3](https://siliconanalysts.com/guide/tsmc-3nm-cost),
  [Tech Insider N2](https://tech-insider.org/tsmc-2nm-wafer-price-2026/)
- Cerebras WSE-3: [Cerebras](https://cerebras.net/chip/), [The Register](https://www.theregister.com/a/5289286)
- SoIC hybrid bonding: [Tom's Hardware](https://www.tomshardware.com/tech-industry/semiconductors/hybrid-bonding-roadmap-examined)
- Open compute-in-ROM compiler (prior art): [arXiv 2608.26206](https://arxiv.org/pdf/2608.26206)

## Addendum: best real model for this chip
Hybrid models that are **also MoE** fit far better than a dense 32B. Area still depends on *stored* weights, but
per-token weight work depends only on *active* weights, and having few attention layers shrinks the KV cache.
(`python3 perf_model.py scale --model nemotron3_nano qwen35_35b_a3b mos32b_hybrid`)

| Model | Stored / active | Attn layers | KV @1M (INT4) | Area (N3) | Power @15k, 1 user | 1M trained? |
|---|---:|---:|---:|---:|---:|---|
| **Nemotron 3 Nano 30B-A3B** | 31.6B / 3.6B | 6 of 52 (2 KV heads) | **1.6 GB** | **2,150–4,600 mm² (3–5 dies)** | **~200 W** | **yes** |
| Qwen3.5-35B-A3B | 35B / 3B | 10 of 40 (2 KV heads) | 5.4 GB | 3,300–6,000 mm² (4–7 dies) | ~390 W | 262k; YaRN to ~1M |
| 32B hybrid (baseline above) | 32B / 32B | 16 of 64 | 17.2 GB | 6,500–9,000 mm² | ~1,050 W | hypothetical |

The Mamba-2 and DeltaNet state sizes are estimates. MoE routing needs every expert hardwired, but each token reads only
about 10% of them. That cuts weight-MAC energy but not ROM area.
