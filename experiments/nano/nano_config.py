"""MOS-NanoH: a miniature model with Nemotron 3 Nano's exact architecture (HF NemotronH code), sized for SKY130."""
from transformers.models.nemotron_h.configuration_nemotron_h import NemotronHConfig

KV_WINDOW = 32       # chip KV cache slots; training uses the same sliding window


def nano_config(**over) -> NemotronHConfig:
    kw = dict(
        vocab_size=64, hidden_size=128, hybrid_override_pattern="MEM*E",
        num_attention_heads=4, num_key_value_heads=1, head_dim=32,
        mamba_num_heads=8, mamba_head_dim=16, n_groups=2, ssm_state_size=8, conv_kernel=4,
        n_routed_experts=4, num_experts_per_tok=2, moe_intermediate_size=64,
        moe_shared_expert_intermediate_size=128, n_shared_experts=1, routed_scaling_factor=2.5,
        norm_topk_prob=True, n_group=1, topk_group=1, mlp_hidden_act="relu2",
        intermediate_size=128, use_mamba_kernels=False, tie_word_embeddings=False,
        chunk_size=32, layer_norm_epsilon=1e-5, use_conv_bias=True, mamba_proj_bias=False,
        attention_bias=False, mlp_bias=False, pad_token_id=0, bos_token_id=0, eos_token_id=0,
        max_position_embeddings=4096, num_logits_to_keep=1,
    )
    kw.update(over)
    c = NemotronHConfig(**kw)
    c._attn_implementation = "eager"
    return c
