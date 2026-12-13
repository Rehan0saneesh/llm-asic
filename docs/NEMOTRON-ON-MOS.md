# Nemotron 3 Nano 30B-A3B compiled onto the MoS chip

**Status:** the real model has been compiled into the chip's mask-ROM contents. Two weight dies hold 31.57B INT4
weights plus 8-bit group multipliers and calibrated per-row requant constants. The image is verified bit-exact
against the checkpoint. Real-weight tiles are generated as RTL, simulated bit-exact, and laid out to an ASAP7 GDS
that meets 400 MHz.

**Not yet done:** silicon, and a quality benchmark beyond the 128-token check below.

**Full-chip RTL:** now done, see `docs/MOS-CHIP.md`. The generic `rtl/chip/` RTL is configured for Nemotron and is
bit-exact against the golden executor with the real weights.

## Where things are
| What | Path |
|---|---|
| Checkpoint (BF16, 63.2 GB, 13 shards, sha256-verified against HF) | `/mnt/sdcard/models/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16/` |
| **Chip ROM image, chosen format** | `/mnt/sdcard/models/nemotron3-nano-mos-rom-g64/` |
| &nbsp;&nbsp;`rom/die{0,1}.rom` | INT4 weight banks (131,072 cells each): the bits that become via/metal masks |
| &nbsp;&nbsp;`rom/die{0,1}.gscale` | UINT8 group multiplier `k`, one per 64 input columns per row |
| &nbsp;&nbsp;`rom/die{0,1}.scales` | per-row FP32 unit scale (compile-time only; folded into M/SH) |
| &nbsp;&nbsp;`rom/die{0,1}.requant` | per-row hardwired `M` (uint16) + `SH` (uint8) |
| &nbsp;&nbsp;`consts.safetensors` | non-ROM constants: RMSNorm γ, Mamba A/D/dt_bias/conv1d, router (fp16) |
| &nbsp;&nbsp;`manifest.json`, `rom_report.md`, `calib.json` | tensor → die/bank/offset/sha256 map, report, activation scales |
| Old per-row, γ-folded image (superseded, see below) | `/mnt/sdcard/models/nemotron3-nano-mos-rom/` |
| Compiler / reader / requant | `mos/compile_model.py`, `mos/rom_image.py`, `mos/requant_from_calib.py` |
| Layer-streaming CPU evaluation + calibration | `experiments/calibrate_nemotron.py`, `experiments/results_nemotron_*.json` |
| Real-weight tiles, ASAP7 GDS | `rtl/nemotron_tiles/` (`build_tiles.py`, `asap7/config.mk`, `asap7/out/6_final.gds`) |

## The ROM image
| | |
|---|---|
| Weights in mask ROM | 31,569,076,224 (all linear layers + embedding + LM head) |
| Format | INT4 `q` × UINT8 `k` per 64 columns × per-row unit scale. Effectively 4.125 bits/weight |
| Banks | 246,628 × 131,072 INT4 cells = 16.16 GB, plus 493 MB of `k` |
| Weight dies (80 Gbit each, 800 mm² at next-gen ROM density) | **2**: die 0 = embedding + layers 0–33 (79.2 Gbit); die 1 = layers 34–51 + LM head (51.0 Gbit) |
| Hardwired non-ROM constants | 8.86M values (norm γ, Mamba A/D/dt/conv, router) |
| Requant constants | 14.0M rows. 17,874 dead rows (0.13%) hardwired to output 0. 1,156 of 5,888 experts got no calibration tokens and use their layer's widest range |
| Verification | sha256 of all 6,006 tensors. 60 sampled tensors re-quantized from the checkpoint and decoded from the image: bit-identical (q, k, scales) |
| Weight error (rel. RMS) | 10.9–12.3% in every role (per-row INT4 would be 15–23%) |

## What it took to make the masked model actually work
1. **RMSNorm γ folding is harmful on this model (now off by default).** The Mamba gated-norm γ has entries down to
   1.2e-6 on channels with large activations. Folding γ into the next matrix makes those weight columns near zero,
   quantization adds noise of normal size to them, and the large activations amplify it. Folded INT8 gave 42% output
   error on layer 0, against 0.6% unfolded. γ now lives in the norm unit (`consts.safetensors`). The first compiled
   image used folding and is superseded.
2. **One scale per row is too coarse; one 8-bit multiplier per 64 weights fixes it.** Full 52-layer run, 128 tokens
   of mixed prose/Q&A/code, compared against the BF16 original (weights quantized, activations BF16):

| Weight format (no folding) | Perplexity (orig 6.16) | KL(orig ‖ chip) | Top-1 agreement | Next-token acc (orig 52.0%) |
|---|---:|---:|---:|---:|
| INT8, one scale per row (reference) | 6.16 | 0.004 | 96.9% | 52.8% |
| **INT4 + 8-bit `k` per 64 (chosen; `g64k8`)** | **6.44 (+4.6%)** | **0.139** | **82.0%** | **52.0%** |
| INT4, one scale per row | 9.63 (+56%) | 0.592 | 61.7% | 50.4% |
| **Actual compiled image `rom-g64`** (decoded from the SD card) | **6.37 (+3.4%)** | **0.136** | **83.6%** | **50.4%** |

3. **The group multiplier costs one 8-bit multiply per 64 MACs.** The RTL (`weights2rtl.gen_rom_grouped`) and golden
   model (`numerics.matvec_grouped`) stay all-integer: `acc = Σ_g k_g · (q_g · x_g)`, then the per-row requant.
4. **Requant pipelining.** Adding the group multiply made the single-cycle path fail 400 MHz on ASAP7 (slack
   −475 ps). Registering the row accumulator before the requant fixed it (slack +415 ps), confirming the requant as
   the critical path. It costs one extra cycle per matvec.

## Real-weight hardware (from the ROM image, calibrated M/SH)
| Tile | Source tensor | Shape | Cycles | Vectors | Mismatches |
|---|---|---:|---:|---:|---:|
| Mamba in_proj | L0 `mixer.in_proj` | 64×128 | 1,026 | 200 | 0 |
| Routed expert down | L1 `experts.0.down_proj` | 64×128 | 1,026 | 200 | 0 |
| Routed expert up | L1 `experts.0.up_proj` | 64×128 | 1,026 | 200 | 0 |
| Shared expert up | L1 `shared_experts.up_proj` | 64×128 | 1,026 | 200 | 0 |
| Attention q | L5 `q_proj` | 64×128 | 1,026 | 200 | 0 |
| LM head | `lm_head` | 64×128 | 1,026 | 200 | 0 |
| **TT-format core → ASAP7 GDS** | L5 `q_proj` rows 0–15, cols 0–15 | 16×16 | 64 | 100 (pin level) | 0 |

**ASAP7 place and route** of that core (`rtl/nemotron_tiles/asap7/out/`): 40 × 40 µm die, 615 µm² of cells (43%
utilization), **400 MHz met with +415 ps slack** (so roughly 480 MHz possible). Zero setup, hold, slew, cap and fanout
violations, route DRC 0, 50 mW. The cycle counts above include the pipelined requant (+1).

## Limits of these results
- **The quality check is small:** 128 tokens of one mixed text, teacher-forced. Next: a real benchmark (e.g.
  MMLU-Pro, RULER at long context) on a GPU machine. The CPU path takes about 26 minutes per 128-token pass.
- **Activations were not quantized in the evaluation.** The chip's INT8 static activation format is only exercised
  in the RTL tiles. Calibration covers 128 tokens; 1,156 experts were unseen. A production calibration needs far
  more tokens.
- **Full-chip RTL (since added, `docs/MOS-CHIP.md`):** it is verified over only 2 tokens in RTL and 8 tokens in the
  golden executor (75% top-1 agreement with float). Activations there are A16.
- **The die count uses next-gen ROM density.** At HC1-class density the same image needs about 5 weight dies (see
  `perf_model.py scale --model nemotron3_nano`).

## Reproduce
```
CK=/mnt/sdcard/models/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16; ROM=/mnt/sdcard/models/nemotron3-nano-mos-rom-g64
.venv/bin/python -m mos.compile_model $CK $ROM --group 64                # ~50 min
.venv/bin/python -m mos.rom_image verify $ROM $CK --sample 30
.venv/bin/python experiments/calibrate_nemotron.py $CK $ROM --tokens 128  # eval of the image + calib.json, ~26 min
.venv/bin/python -m mos.requant_from_calib $ROM $ROM/calib.json
.venv/bin/python rtl/nemotron_tiles/build_tiles.py $ROM
source ~/eda/orfs-env.sh && make -C $FLOW_HOME $ORFS_MAKE_ARGS DESIGN_CONFIG=$PWD/rtl/nemotron_tiles/asap7/config.mk
# format sweep: MOS_NOFOLD=1 MOS_QMODE={row,g64k8,int8,...} experiments/calibrate_nemotron.py ... (fake-quant from checkpoint)
```
