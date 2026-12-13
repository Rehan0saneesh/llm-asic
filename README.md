# llm-asic

Model-on-silicon LLM ASICs. Weights are hardwired (ChatJimmy / Taalas HC1 style) and the KV cache is in on-die
SRAM only. There is no external memory.

- **MOS-1M:** big, multi-die chip that holds 1M tokens of context on-chip.
- **MOS-C:** small single-die chip with a hardware Compaction Engine, so one session runs indefinitely.

Design and stages are in `PLAN.md`.

```
python3 perf_model.py big          # 1M-context chip: area, decode speed, prefill time
python3 perf_model.py small        # compacting chip: area + simulated 1M-token session
python3 perf_model.py small --budget 16384 --session 5000000 --model llama1b
```

## Layout
- `PLAN.md`: the two chips and the stages
- `ARCH.md`: block-level microarchitecture, measured results, and design decisions
- `perf_model.py`: chip-level speed and area model (stdlib only)
- `mos/numerics.py`: bit-exact integer numerics, the golden model
- `mos/weights2rtl.py`: the model-on-silicon compiler (quantized weights → hardwired SystemVerilog)
- `rtl/test_matvec.py`: generate → Verilator bit-exact check → Yosys transistor estimate
- `experiments/compaction.py`: Stage 1 test of how well compaction preserves the passkey (PyTorch, CPU)

Setup: `python3 -m venv .venv && .venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu && .venv/bin/pip install numpy transformers accelerate`
Also needs `verilator` and `yosys` (both installed with pacman).
