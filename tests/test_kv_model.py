"""Unit tests for analytical KV-cache memory planner and GPU roofline model."""

from __future__ import annotations

import pytest

from inferlens_bench.kv_model import (
    GPU_PRESETS,
    MODEL_PRESETS,
    ModelSpec,
    compute_kv_plan,
    compute_roofline,
    kv_bytes_per_token,
)


def test_kv_bytes_per_token_gqa_vs_mha_vs_mqa() -> None:
    base = ModelSpec(
        name="test-model",
        params_billion=8.0,
        num_layers=32,
        num_q_heads=32,
        num_kv_heads=8,
        head_dim=128,
        attention="gqa",
    )
    mha = ModelSpec(**{**base.__dict__, "attention": "mha"})
    mqa = ModelSpec(**{**base.__dict__, "attention": "mqa"})

    # FP16 = 2 bytes: 2 * 32 * kv_heads * 128 * 2
    gqa_b = kv_bytes_per_token(base, "fp16")
    mha_b = kv_bytes_per_token(mha, "fp16")
    mqa_b = kv_bytes_per_token(mqa, "fp16")

    assert gqa_b == 2 * 32 * 8 * 128 * 2
    assert mha_b == gqa_b * 4
    assert mqa_b == gqa_b / 8


def test_kv_bytes_per_token_mla_and_dtype_scaling() -> None:
    mla = MODEL_PRESETS["deepseek-v2-lite"]
    # MLA stores (kv_lora_rank + qk_rope_head_dim) per layer
    fp16_b = kv_bytes_per_token(mla, "fp16")
    fp8_b = kv_bytes_per_token(mla, "fp8")
    int4_b = kv_bytes_per_token(mla, "int4")

    assert fp16_b == 27 * (512 + 64) * 2
    assert fp8_b == fp16_b / 2.0
    assert int4_b == fp16_b / 4.0


def test_paged_attention_block_fragmentation() -> None:
    model = MODEL_PRESETS["llama-3.1-8b"]
    gpu = GPU_PRESETS["h100-sxm"]

    aligned = compute_kv_plan(model, gpu, seq_len=1024, batch_size=4, paged_block_size=16)
    assert aligned.allocated_blocks_per_seq == 64
    assert aligned.fragmentation_pct == 0.0
    assert aligned.fragmentation_waste_mb_per_seq == 0.0

    unaligned = compute_kv_plan(model, gpu, seq_len=1025, batch_size=4, paged_block_size=16)
    assert unaligned.allocated_blocks_per_seq == 65
    assert unaligned.allocated_tokens_per_seq == 1040
    assert unaligned.fragmentation_waste_mb_per_seq > 0.0
    assert unaligned.fragmentation_pct == pytest.approx(15 / 1040 * 100.0, rel=1e-3)


def test_vram_capacity_and_oom_detection() -> None:
    # 70B FP16 weights (~131.5 GiB) cannot fit on a single 24GB L4
    oom = compute_kv_plan(
        MODEL_PRESETS["llama-3.1-70b"],
        GPU_PRESETS["l4-24gb"],
        seq_len=4096,
        batch_size=1,
        weight_dtype="fp16",
        kv_dtype="fp16",
    )
    assert oom.kv_budget_gb == 0.0
    assert oom.max_concurrent_seqs == 0
    assert oom.fits_in_vram is False

    # 70B FP8 on 2x H100 (160GB VRAM) fits cleanly with high concurrency
    ok = compute_kv_plan(
        MODEL_PRESETS["llama-3.1-70b"],
        GPU_PRESETS["h100-sxm-2x"],
        seq_len=8192,
        batch_size=16,
        weight_dtype="fp8",
        kv_dtype="fp8",
    )
    assert ok.fits_in_vram is True
    assert ok.max_concurrent_seqs >= 16


def test_roofline_ridge_point_and_regimes() -> None:
    model = MODEL_PRESETS["llama-3.1-8b"]
    gpu = GPU_PRESETS["h100-sxm"]

    rep = compute_roofline(
        model, gpu, prompt_tokens=2048, batch_size=1, weight_dtype="fp16", kv_dtype="fp16"
    )
    expected_ridge = gpu.fp16_tflops / gpu.hbm_bandwidth_tb_s
    assert rep.ridge_point_flops_per_byte == pytest.approx(expected_ridge, rel=1e-3)
    # Single-batch decode is strictly memory-bandwidth bound; long prefill is compute-bound
    assert rep.decode_regime == "memory_bound"
    assert rep.prefill_regime == "compute_bound"
    assert rep.theoretical_ttft_ms > 0.0
    assert rep.theoretical_itl_ms > 0.0
    assert rep.theoretical_decode_tok_s > 0.0


def test_kv_plan_validation_errors() -> None:
    with pytest.raises(ValueError):
        compute_kv_plan(MODEL_PRESETS["llama-3.1-8b"], GPU_PRESETS["h100-sxm"], seq_len=0)
    with pytest.raises(ValueError):
        compute_kv_plan(
            MODEL_PRESETS["llama-3.1-8b"], GPU_PRESETS["h100-sxm"], gpu_memory_utilization=1.5
        )
