"""CLI entry point for inferlens-bench.

Commands:
- inferlens-bench serve
- inferlens-bench profile --mode local|live-api
- inferlens-bench kv-plan
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from .gateway import create_gateway_app
from .kv_model import GPU_PRESETS, MODEL_PRESETS, compute_kv_plan, compute_roofline
from .profiler import (
    ConcurrencyLevelSummary,
    LocalSSEReferenceConfig,
    run_local_reference_benchmark,
    run_profile_sweep,
)


def _format_profile_table(results: Sequence[ConcurrencyLevelSummary]) -> str:
    header = (
        f"{'Source':<28} {'Conc':>4} {'OK/Tot':>7} "
        f"{'TTFT p50':>9} {'TTFT p95':>9} {'ITL p50':>8} {'ITL p95':>8} {'ITL p99':>8} "
        f"{'E2E p50':>9} {'Tok/s':>8} {'$/1M':>7}"
    )
    sep = "-" * len(header)
    rows = [header, sep]
    for r in results:
        rows.append(
            f"{r.source:<28} {r.concurrency:>4} {r.requests_ok:>3}/{r.requests_total:<3} "
            f"{r.ttft_p50_ms:>8.2f}ms {r.ttft_p95_ms:>8.2f}ms "
            f"{r.itl_p50_ms:>7.2f}ms {r.itl_p95_ms:>7.2f}ms {r.itl_p99_ms:>7.2f}ms "
            f"{r.e2e_p50_ms:>8.2f}ms {r.throughput_tok_s:>8.2f} ${r.cost_per_1m_tokens_usd:>6.3f}"
        )
    return "\n".join(rows)


def _cmd_serve(args: argparse.Namespace) -> int:
    app = create_gateway_app()
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


def _cmd_profile(args: argparse.Namespace) -> int:
    concurrency_levels = [int(x.strip()) for x in args.concurrency.split(",") if x.strip()]
    if args.mode == "local":
        cfg = LocalSSEReferenceConfig(
            base_prefill_ms=args.base_prefill_ms,
            prefill_ms_per_concurrent=args.prefill_slope_ms,
            base_decode_itl_ms=args.base_itl_ms,
            decode_ms_per_concurrent=args.itl_slope_ms,
            fault_rate=args.fault_rate,
        )
        results = asyncio.run(
            run_local_reference_benchmark(
                concurrency_levels=concurrency_levels,
                requests_per_level=args.requests,
                max_tokens=args.max_tokens,
                server_config=cfg,
                input_cost_per_1m=args.input_cost,
                output_cost_per_1m=args.output_cost,
            )
        )
    else:
        if not args.url:
            print("Error: --url is required when --mode live-api is selected.", file=sys.stderr)
            return 2
        results = asyncio.run(
            run_profile_sweep(
                endpoint=args.url,
                model=args.model,
                source="live_external_endpoint",
                concurrency_levels=concurrency_levels,
                requests_per_level=args.requests,
                max_tokens=args.max_tokens,
                api_key=args.api_key,
                input_cost_per_1m=args.input_cost,
                output_cost_per_1m=args.output_cost,
            )
        )

    print(_format_profile_table(results))
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps([r.to_dict() for r in results], indent=2), encoding="utf-8"
        )
        print(f"\nSaved JSON report to {out_path}")
    return 0


def _cmd_kv_plan(args: argparse.Namespace) -> int:
    if args.model not in MODEL_PRESETS:
        print(
            f"Unknown model preset '{args.model}'. Available: {', '.join(sorted(MODEL_PRESETS))}",
            file=sys.stderr,
        )
        return 2
    if args.gpu not in GPU_PRESETS:
        print(
            f"Unknown GPU preset '{args.gpu}'. Available: {', '.join(sorted(GPU_PRESETS))}",
            file=sys.stderr,
        )
        return 2

    model = MODEL_PRESETS[args.model]
    gpu = GPU_PRESETS[args.gpu]
    plan = compute_kv_plan(
        model,
        gpu,
        seq_len=args.seq_len,
        batch_size=args.batch_size,
        weight_dtype=args.weight_dtype,
        kv_dtype=args.kv_dtype,
        paged_block_size=args.block_size,
        gpu_memory_utilization=args.gpu_util,
    )
    roofline = compute_roofline(
        model,
        gpu,
        prompt_tokens=args.prompt_tokens,
        kv_context_tokens=args.seq_len,
        batch_size=args.batch_size,
        weight_dtype=args.weight_dtype,
        kv_dtype=args.kv_dtype,
    )

    if args.json:
        print(json.dumps({"kv_plan": plan.to_dict(), "roofline": roofline.to_dict()}, indent=2))
        return 0

    print(f"Model: {plan.model_name} ({plan.attention.upper()}, weights={plan.weight_dtype}, kv={plan.kv_dtype})")
    print(f"Hardware: {plan.gpu_name} (usable VRAM={plan.usable_vram_gb:.2f} GiB, ridge={roofline.ridge_point_flops_per_byte:.1f} FLOPs/B)")
    print(
        f"KV Cache: {plan.kv_bytes_per_token:.0f} B/tok | "
        f"Logical={plan.logical_kv_per_seq_mb:.2f} MiB/seq | "
        f"Allocated={plan.allocated_kv_per_seq_mb:.2f} MiB/seq ({plan.allocated_blocks_per_seq} blocks, {plan.fragmentation_pct:.2f}% waste)"
    )
    print(
        f"Capacity: Weights={plan.model_weights_gb:.2f} GiB | KV Budget={plan.kv_budget_gb:.2f} GiB | "
        f"Batch({plan.batch_size})={plan.total_kv_batch_gb:.2f} GiB | "
        f"Max Concurrent={plan.max_concurrent_seqs} | Fits={plan.fits_in_vram}"
    )
    print(
        f"Roofline: Prefill={roofline.prefill_regime} (AI={roofline.prefill_arithmetic_intensity:.1f}, TTFT floor={roofline.theoretical_ttft_ms:.2f} ms) | "
        f"Decode={roofline.decode_regime} (AI={roofline.decode_arithmetic_intensity:.2f}, ITL floor={roofline.theoretical_itl_ms:.2f} ms, ceiling={roofline.theoretical_decode_tok_s:.1f} tok/s)"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="inferlens-bench",
        description="Multi-upstream LLM router, SSE TTFT/ITL profiler, and KV-cache roofline planner.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Run the FastAPI OpenAI-compatible routing gateway.")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8080)
    p_serve.add_argument("--log-level", default="info")
    p_serve.set_defaults(func=_cmd_serve)

    p_prof = sub.add_parser("profile", help="Run async SSE TTFT/ITL/throughput profiler.")
    p_prof.add_argument("--mode", choices=["local", "live-api"], default="local")
    p_prof.add_argument("--url", default="", help="OpenAI-compatible /v1/chat/completions URL (live-api mode).")
    p_prof.add_argument("--model", default="local-reference-llm")
    p_prof.add_argument("--api-key", default="")
    p_prof.add_argument("--concurrency", default="1,4,8,16")
    p_prof.add_argument("--requests", type=int, default=16, help="Minimum requests per concurrency level.")
    p_prof.add_argument("--max-tokens", type=int, default=32)
    p_prof.add_argument("--input-cost", type=float, default=0.20, help="USD per 1M input tokens.")
    p_prof.add_argument("--output-cost", type=float, default=0.60, help="USD per 1M output tokens.")
    p_prof.add_argument("--base-prefill-ms", type=float, default=18.0)
    p_prof.add_argument("--prefill-slope-ms", type=float, default=4.5)
    p_prof.add_argument("--base-itl-ms", type=float, default=6.0)
    p_prof.add_argument("--itl-slope-ms", type=float, default=0.85)
    p_prof.add_argument("--fault-rate", type=float, default=0.0)
    p_prof.add_argument("--json-out", default="")
    p_prof.set_defaults(func=_cmd_profile)

    p_kv = sub.add_parser("kv-plan", help="Compute analytical KV-cache footprint and GPU roofline ceilings.")
    p_kv.add_argument("--model", default="llama-3.1-70b", choices=sorted(MODEL_PRESETS))
    p_kv.add_argument("--gpu", default="h100-sxm-2x", choices=sorted(GPU_PRESETS))
    p_kv.add_argument("--seq-len", type=int, default=8192)
    p_kv.add_argument("--prompt-tokens", type=int, default=1024)
    p_kv.add_argument("--batch-size", type=int, default=16)
    p_kv.add_argument("--weight-dtype", default="fp8", choices=["fp16", "bf16", "fp8", "int8", "int4"])
    p_kv.add_argument("--kv-dtype", default="fp8", choices=["fp16", "bf16", "fp8", "int8", "int4"])
    p_kv.add_argument("--block-size", type=int, default=16)
    p_kv.add_argument("--gpu-util", type=float, default=0.90)
    p_kv.add_argument("--json", action="store_true")
    p_kv.set_defaults(func=_cmd_kv_plan)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
