"""Async integration tests for the SSE streaming profiler and local_sse_reference_server."""

from __future__ import annotations

import pytest

from inferlens_bench.profiler import (
    LocalSSEReferenceConfig,
    percentile,
    run_local_reference_benchmark,
)


def test_percentile_linear_interpolation() -> None:
    assert percentile([], 50) == 0.0
    assert percentile([42.0], 99) == 42.0
    assert percentile([10.0, 20.0, 30.0, 40.0], 50) == 25.0
    assert percentile([10.0, 20.0, 30.0, 40.0], 95) == pytest.approx(38.5)


@pytest.mark.asyncio
async def test_live_sse_profiler_against_local_reference_server() -> None:
    cfg = LocalSSEReferenceConfig(
        base_prefill_ms=8.0,
        prefill_ms_per_concurrent=3.0,
        base_decode_itl_ms=2.5,
        decode_ms_per_concurrent=0.5,
        jitter_fraction=0.02,
        fault_rate=0.0,
    )
    results = await run_local_reference_benchmark(
        concurrency_levels=(1, 4),
        requests_per_level=4,
        max_tokens=12,
        server_config=cfg,
        input_cost_per_1m=0.20,
        output_cost_per_1m=0.60,
    )
    assert len(results) == 2
    c1, c4 = results

    assert c1.source == "local_sse_reference_server"
    assert c1.requests_ok == 4
    assert c1.requests_failed == 0
    assert c1.ttft_p50_ms > 0.0
    assert c1.itl_p50_ms > 0.0
    assert c1.itl_p99_ms >= c1.itl_p95_ms >= c1.itl_p50_ms
    assert c1.throughput_tok_s > 0.0
    assert c1.cost_per_1m_tokens_usd > 0.0

    # Higher concurrency yields higher aggregate token throughput
    assert c4.requests_ok == 4
    assert c4.throughput_tok_s > c1.throughput_tok_s


@pytest.mark.asyncio
async def test_local_reference_server_fault_injection() -> None:
    cfg = LocalSSEReferenceConfig(
        base_prefill_ms=2.0,
        base_decode_itl_ms=1.0,
        fault_rate=1.0,
        fault_status_code=503,
    )
    results = await run_local_reference_benchmark(
        concurrency_levels=(2,),
        requests_per_level=2,
        max_tokens=4,
        server_config=cfg,
    )
    assert len(results) == 1
    assert results[0].requests_ok == 0
    assert results[0].requests_failed == 2
    assert results[0].error_rate == 1.0
