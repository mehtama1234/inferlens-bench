"""Analytical KV-cache memory planner and GPU roofline calculator.

Supports MHA, GQA, MQA, and MLA (Multi-Head Latent Attention), FP16/BF16/FP8/INT4
precision, PagedAttention block fragmentation, and compute vs. HBM bandwidth
roofline ceilings for sanity-checking live inference measurements.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Literal

AttentionType = Literal["mha", "gqa", "mqa", "mla"]
DType = Literal["fp16", "bf16", "fp8", "int8", "int4"]

DTYPE_BYTES: dict[str, float] = {
    "fp16": 2.0,
    "bf16": 2.0,
    "fp8": 1.0,
    "int8": 1.0,
    "int4": 0.5,
}


@dataclass(frozen=True)
class ModelSpec:
    name: str
    params_billion: float
    num_layers: int
    num_q_heads: int
    num_kv_heads: int
    head_dim: int
    attention: AttentionType = "gqa"
    # MLA-specific dimensions (used when attention == "mla")
    kv_lora_rank: int = 512
    qk_rope_head_dim: int = 64


@dataclass(frozen=True)
class GPUSpec:
    name: str
    vram_gb: float
    hbm_bandwidth_tb_s: float
    fp16_tflops: float
    fp8_tflops: float | None = None
    gpu_count: int = 1

    @property
    def total_vram_gb(self) -> float:
        return self.vram_gb * self.gpu_count

    @property
    def total_bandwidth_tb_s(self) -> float:
        return self.hbm_bandwidth_tb_s * self.gpu_count

    def peak_tflops(self, dtype: DType) -> float:
        if dtype in ("fp8", "int8", "int4") and self.fp8_tflops is not None:
            return self.fp8_tflops * self.gpu_count
        return self.fp16_tflops * self.gpu_count


MODEL_PRESETS: dict[str, ModelSpec] = {
    "llama-3.1-70b": ModelSpec(
        name="meta-llama/Llama-3.1-70B-Instruct",
        params_billion=70.6,
        num_layers=80,
        num_q_heads=64,
        num_kv_heads=8,
        head_dim=128,
        attention="gqa",
    ),
    "llama-3.1-8b": ModelSpec(
        name="meta-llama/Llama-3.1-8B-Instruct",
        params_billion=8.03,
        num_layers=32,
        num_q_heads=32,
        num_kv_heads=8,
        head_dim=128,
        attention="gqa",
    ),
    "qwen2.5-7b": ModelSpec(
        name="Qwen/Qwen2.5-7B-Instruct",
        params_billion=7.6,
        num_layers=28,
        num_q_heads=28,
        num_kv_heads=4,
        head_dim=128,
        attention="gqa",
    ),
    "deepseek-v2-lite": ModelSpec(
        name="deepseek-ai/DeepSeek-V2-Lite-Chat",
        params_billion=15.7,
        num_layers=27,
        num_q_heads=16,
        num_kv_heads=16,
        head_dim=128,
        attention="mla",
        kv_lora_rank=512,
        qk_rope_head_dim=64,
    ),
    "llama-3.2-3b": ModelSpec(
        name="meta-llama/Llama-3.2-3B-Instruct",
        params_billion=3.21,
        num_layers=28,
        num_q_heads=24,
        num_kv_heads=8,
        head_dim=128,
        attention="gqa",
    ),
}

GPU_PRESETS: dict[str, GPUSpec] = {
    "h100-sxm": GPUSpec(
        name="NVIDIA H100 SXM5 80GB",
        vram_gb=80.0,
        hbm_bandwidth_tb_s=3.35,
        fp16_tflops=989.0,
        fp8_tflops=1979.0,
        gpu_count=1,
    ),
    "h100-sxm-2x": GPUSpec(
        name="2x NVIDIA H100 SXM5 80GB",
        vram_gb=80.0,
        hbm_bandwidth_tb_s=3.35,
        fp16_tflops=989.0,
        fp8_tflops=1979.0,
        gpu_count=2,
    ),
    "a100-80gb": GPUSpec(
        name="NVIDIA A100 SXM4 80GB",
        vram_gb=80.0,
        hbm_bandwidth_tb_s=2.039,
        fp16_tflops=312.0,
        fp8_tflops=312.0,
        gpu_count=1,
    ),
    "l4-24gb": GPUSpec(
        name="NVIDIA L4 24GB",
        vram_gb=24.0,
        hbm_bandwidth_tb_s=0.30,
        fp16_tflops=121.0,
        fp8_tflops=242.0,
        gpu_count=1,
    ),
    "cpu-local": GPUSpec(
        name="Local Workstation CPU (DDR5)",
        vram_gb=32.0,
        hbm_bandwidth_tb_s=0.08,
        fp16_tflops=4.0,
        fp8_tflops=8.0,
        gpu_count=1,
    ),
}


@dataclass(frozen=True)
class KVPlanReport:
    model_name: str
    gpu_name: str
    attention: AttentionType
    weight_dtype: DType
    kv_dtype: DType
    seq_len: int
    batch_size: int
    paged_block_size: int
    kv_bytes_per_token: float
    logical_kv_per_seq_mb: float
    allocated_blocks_per_seq: int
    allocated_tokens_per_seq: int
    allocated_kv_per_seq_mb: float
    fragmentation_waste_mb_per_seq: float
    fragmentation_pct: float
    total_kv_batch_gb: float
    model_weights_gb: float
    activation_overhead_gb: float
    usable_vram_gb: float
    kv_budget_gb: float
    max_concurrent_seqs: int
    fits_in_vram: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RooflineReport:
    model_name: str
    gpu_name: str
    weight_dtype: DType
    kv_dtype: DType
    prompt_tokens: int
    batch_size: int
    peak_tflops: float
    hbm_bandwidth_tb_s: float
    ridge_point_flops_per_byte: float
    prefill_arithmetic_intensity: float
    prefill_regime: Literal["compute_bound", "memory_bound"]
    decode_arithmetic_intensity: float
    decode_regime: Literal["compute_bound", "memory_bound"]
    theoretical_ttft_ms: float
    theoretical_itl_ms: float
    theoretical_decode_tok_s: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def kv_bytes_per_token(model: ModelSpec, kv_dtype: DType) -> float:
    """Return exact KV-cache bytes stored per token across all layers."""
    if kv_dtype not in DTYPE_BYTES:
        raise ValueError(f"Unsupported kv_dtype: {kv_dtype}")
    b = DTYPE_BYTES[kv_dtype]

    if model.attention == "mla":
        # MLA caches a single compressed KV latent vector + decoupled RoPE key per layer
        elements_per_layer = model.kv_lora_rank + model.qk_rope_head_dim
        return float(model.num_layers * elements_per_layer * b)

    if model.attention == "mqa":
        kv_heads = 1
    elif model.attention == "mha":
        kv_heads = model.num_q_heads
    else:  # gqa
        kv_heads = model.num_kv_heads

    # Factor of 2 for K and V tensors
    return float(2 * model.num_layers * kv_heads * model.head_dim * b)


def compute_kv_plan(
    model: ModelSpec,
    gpu: GPUSpec,
    *,
    seq_len: int = 4096,
    batch_size: int = 16,
    weight_dtype: DType = "fp16",
    kv_dtype: DType = "fp16",
    paged_block_size: int = 16,
    gpu_memory_utilization: float = 0.90,
    activation_overhead_gb: float = 1.5,
) -> KVPlanReport:
    """Calculate exact KV-cache footprint, PagedAttention waste, and max concurrency."""
    if seq_len <= 0:
        raise ValueError("seq_len must be > 0")
    if batch_size <= 0:
        raise ValueError("batch_size must be > 0")
    if paged_block_size <= 0:
        raise ValueError("paged_block_size must be > 0")
    if not (0.1 <= gpu_memory_utilization <= 1.0):
        raise ValueError("gpu_memory_utilization must be in [0.1, 1.0]")

    bytes_per_tok = kv_bytes_per_token(model, kv_dtype)
    logical_bytes = seq_len * bytes_per_tok

    allocated_blocks = math.ceil(seq_len / paged_block_size)
    allocated_tokens = allocated_blocks * paged_block_size
    allocated_bytes = allocated_tokens * bytes_per_tok
    waste_bytes = allocated_bytes - logical_bytes
    frag_pct = (waste_bytes / allocated_bytes * 100.0) if allocated_bytes > 0 else 0.0

    mib = 1024.0**2
    gib = 1024.0**3

    logical_mb = logical_bytes / mib
    allocated_mb = allocated_bytes / mib
    waste_mb = waste_bytes / mib
    total_kv_batch_gb = (allocated_bytes * batch_size) / gib

    # Model weights in GiB (1e9 params * bytes / 1024^3)
    weight_bytes = DTYPE_BYTES[weight_dtype]
    model_weights_gb = (model.params_billion * 1e9 * weight_bytes) / gib

    usable_vram_gb = gpu.total_vram_gb * gpu_memory_utilization
    kv_budget_gb = max(0.0, usable_vram_gb - model_weights_gb - activation_overhead_gb)

    allocated_gb_per_seq = allocated_bytes / gib
    max_concurrent = int(kv_budget_gb // allocated_gb_per_seq) if allocated_gb_per_seq > 0 else 0
    fits = total_kv_batch_gb <= kv_budget_gb and kv_budget_gb > 0

    return KVPlanReport(
        model_name=model.name,
        gpu_name=gpu.name,
        attention=model.attention,
        weight_dtype=weight_dtype,
        kv_dtype=kv_dtype,
        seq_len=seq_len,
        batch_size=batch_size,
        paged_block_size=paged_block_size,
        kv_bytes_per_token=round(bytes_per_tok, 2),
        logical_kv_per_seq_mb=round(logical_mb, 3),
        allocated_blocks_per_seq=allocated_blocks,
        allocated_tokens_per_seq=allocated_tokens,
        allocated_kv_per_seq_mb=round(allocated_mb, 3),
        fragmentation_waste_mb_per_seq=round(waste_mb, 3),
        fragmentation_pct=round(frag_pct, 3),
        total_kv_batch_gb=round(total_kv_batch_gb, 3),
        model_weights_gb=round(model_weights_gb, 3),
        activation_overhead_gb=round(activation_overhead_gb, 3),
        usable_vram_gb=round(usable_vram_gb, 3),
        kv_budget_gb=round(kv_budget_gb, 3),
        max_concurrent_seqs=max_concurrent,
        fits_in_vram=fits,
    )


def compute_roofline(
    model: ModelSpec,
    gpu: GPUSpec,
    *,
    prompt_tokens: int = 1024,
    kv_context_tokens: int | None = None,
    batch_size: int = 1,
    weight_dtype: DType = "fp16",
    kv_dtype: DType = "fp16",
) -> RooflineReport:
    """Compute hardware roofline ceilings (ridge point, TTFT floor, ITL floor)."""
    if prompt_tokens <= 0 or batch_size <= 0:
        raise ValueError("prompt_tokens and batch_size must be > 0")

    peak_tflops = gpu.peak_tflops(weight_dtype)
    bw_tb_s = gpu.total_bandwidth_tb_s
    # Ridge point = (TFLOP/s * 1e12) / (TB/s * 1e12) = peak_tflops / bw_tb_s (FLOPs/byte)
    ridge_point = peak_tflops / bw_tb_s

    params = model.params_billion * 1e9
    weight_bytes_total = params * DTYPE_BYTES[weight_dtype]
    context_len = kv_context_tokens if kv_context_tokens is not None else prompt_tokens
    kv_bytes_read = kv_bytes_per_token(model, kv_dtype) * context_len * batch_size

    # Prefill: 2 * N * prompt_tokens * batch_size FLOPs; weights read once (+ KV write)
    prefill_flops = 2.0 * params * prompt_tokens * batch_size
    prefill_bytes = weight_bytes_total + kv_bytes_read
    prefill_ai = prefill_flops / prefill_bytes
    prefill_regime: Literal["compute_bound", "memory_bound"] = (
        "compute_bound" if prefill_ai >= ridge_point else "memory_bound"
    )
    prefill_compute_s = prefill_flops / (peak_tflops * 1e12)
    prefill_mem_s = prefill_bytes / (bw_tb_s * 1e12)
    theoretical_ttft_ms = max(prefill_compute_s, prefill_mem_s) * 1000.0

    # Decode step (1 token per sequence in batch): 2 * N * B FLOPs; read weights + full KV cache
    decode_flops = 2.0 * params * batch_size
    decode_bytes = weight_bytes_total + kv_bytes_read
    decode_ai = decode_flops / decode_bytes
    decode_regime: Literal["compute_bound", "memory_bound"] = (
        "compute_bound" if decode_ai >= ridge_point else "memory_bound"
    )
    decode_compute_s = decode_flops / (peak_tflops * 1e12)
    decode_mem_s = decode_bytes / (bw_tb_s * 1e12)
    decode_step_s = max(decode_compute_s, decode_mem_s)
    theoretical_itl_ms = decode_step_s * 1000.0
    theoretical_decode_tok_s = batch_size / decode_step_s if decode_step_s > 0 else 0.0

    return RooflineReport(
        model_name=model.name,
        gpu_name=gpu.name,
        weight_dtype=weight_dtype,
        kv_dtype=kv_dtype,
        prompt_tokens=prompt_tokens,
        batch_size=batch_size,
        peak_tflops=round(peak_tflops, 2),
        hbm_bandwidth_tb_s=round(bw_tb_s, 3),
        ridge_point_flops_per_byte=round(ridge_point, 2),
        prefill_arithmetic_intensity=round(prefill_ai, 2),
        prefill_regime=prefill_regime,
        decode_arithmetic_intensity=round(decode_ai, 2),
        decode_regime=decode_regime,
        theoretical_ttft_ms=round(theoretical_ttft_ms, 3),
        theoretical_itl_ms=round(theoretical_itl_ms, 3),
        theoretical_decode_tok_s=round(theoretical_decode_tok_s, 2),
    )
