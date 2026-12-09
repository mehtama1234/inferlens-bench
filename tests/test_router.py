"""Unit and async integration tests for MultiUpstreamRouter, CircuitBreaker, and TokenBucket."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from inferlens_bench.router import (
    BackendConfig,
    CircuitBreaker,
    CircuitState,
    MultiUpstreamRouter,
    NoHealthyBackendError,
    Priority,
    PriorityAdmissionQueue,
    TokenBucket,
)


def test_circuit_breaker_full_lifecycle() -> None:
    now = [0.0]
    cb = CircuitBreaker(
        failure_threshold=2,
        recovery_timeout_s=10.0,
        half_open_max_calls=1,
        clock=lambda: now[0],
    )
    assert cb.state == CircuitState.CLOSED
    assert cb.allow_request() is True

    cb.record_failure()
    assert cb.state == CircuitState.CLOSED
    cb.record_failure()
    assert cb.state == CircuitState.OPEN
    assert cb.allow_request() is False

    # Advance past recovery timeout -> HALF_OPEN allows 1 probe
    now[0] = 10.5
    assert cb.state == CircuitState.HALF_OPEN
    assert cb.allow_request() is True
    assert cb.allow_request() is False  # second concurrent probe blocked

    # Probe failure trips breaker back to OPEN
    cb.record_failure()
    assert cb.state == CircuitState.OPEN

    # Advance again -> HALF_OPEN -> probe succeeds -> CLOSED
    now[0] = 21.0
    assert cb.allow_request() is True
    cb.record_success()
    assert cb.state == CircuitState.CLOSED


def test_token_bucket_rate_limit_and_refill() -> None:
    now = [0.0]
    tb = TokenBucket(rate_rps=2.0, capacity=2.0, clock=lambda: now[0])
    assert tb.try_acquire(1.0) is True
    assert tb.try_acquire(1.0) is True
    assert tb.try_acquire(1.0) is False

    now[0] = 0.5  # refills 1.0 token
    assert tb.try_acquire(1.0) is True
    assert tb.try_acquire(1.0) is False


@pytest.mark.asyncio
async def test_priority_admission_queue_ordering() -> None:
    q = PriorityAdmissionQueue(max_concurrent=1)
    order: list[str] = []

    await q.acquire(Priority.NORMAL)

    async def waiter(label: str, prio: Priority) -> None:
        await q.acquire(prio)
        order.append(label)
        await q.release()

    t_low = asyncio.create_task(waiter("low", Priority.LOW))
    t_norm = asyncio.create_task(waiter("normal", Priority.NORMAL))
    t_high = asyncio.create_task(waiter("high", Priority.HIGH))
    await asyncio.sleep(0.02)

    assert q.queued_count == 3
    await q.release()
    await asyncio.gather(t_low, t_norm, t_high)

    assert order == ["high", "normal", "low"]


@pytest.mark.asyncio
async def test_router_ewma_failover_on_503_and_circuit_opening() -> None:
    calls: dict[str, int] = {"primary": 0, "secondary": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if "primary" in str(request.url):
            calls["primary"] += 1
            return httpx.Response(503, json={"error": "overloaded"})
        calls["secondary"] += 1
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        router = MultiUpstreamRouter(
            [
                BackendConfig(
                    name="primary",
                    base_url="http://primary.local",
                    model="m1",
                    input_cost_per_1m=0.10,
                    output_cost_per_1m=0.10,
                    initial_latency_ms=10.0,
                    circuit_failure_threshold=2,
                    circuit_recovery_timeout_s=60.0,
                ),
                BackendConfig(
                    name="secondary",
                    base_url="http://secondary.local",
                    model="m2",
                    input_cost_per_1m=2.00,
                    output_cost_per_1m=2.00,
                    initial_latency_ms=40.0,
                    circuit_failure_threshold=2,
                ),
            ],
            http_client=client,
        )

        # First 2 requests hit primary (503) and failover to secondary (200)
        for _ in range(2):
            data, chosen, latency_ms = await router.route_chat_completion(
                {"messages": [{"role": "user", "content": "hi"}]}
            )
            assert chosen == "secondary"
            assert latency_ms >= 0.0
            assert data["choices"][0]["message"]["content"] == "ok"

        assert router.backends["primary"].breaker.state == CircuitState.OPEN
        assert calls["primary"] == 2
        assert calls["secondary"] == 2

        # 3rd request skips primary immediately because its circuit is OPEN
        _, chosen, _ = await router.route_chat_completion(
            {"messages": [{"role": "user", "content": "hi again"}]}
        )
        assert chosen == "secondary"
        assert calls["primary"] == 2
        assert calls["secondary"] == 3
        assert router.total_failovers == 2


@pytest.mark.asyncio
async def test_router_stream_failover_on_429() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "rate-limited" in str(request.url):
            return httpx.Response(429, json={"error": "rate limit exceeded"})
        sse = (
            f"data: {json.dumps({'choices': [{'delta': {'content': 'hello'}}]})}\n\n"
            "data: [DONE]\n\n"
        ).encode()
        return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        router = MultiUpstreamRouter(
            [
                BackendConfig(
                    name="rl-backend",
                    base_url="http://rate-limited.local",
                    model="m1",
                    initial_latency_ms=5.0,
                ),
                BackendConfig(
                    name="healthy-stream",
                    base_url="http://healthy.local",
                    model="m2",
                    initial_latency_ms=30.0,
                ),
            ],
            http_client=client,
        )
        chosen, stream_iter = await router.route_chat_completion_stream(
            {"messages": [{"role": "user", "content": "stream"}]}
        )
        chunks = [chunk async for chunk in stream_iter]
        body = b"".join(chunks).decode("utf-8")
        assert chosen == "healthy-stream"
        assert "hello" in body
        assert "[DONE]" in body
        assert router.total_failovers == 1


@pytest.mark.asyncio
async def test_router_cost_tier_and_no_healthy_backend_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "fail" in str(request.url):
            return httpx.Response(500, json={"error": "boom"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "cheap"}}]})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        router = MultiUpstreamRouter(
            [
                BackendConfig(
                    name="expensive-quality",
                    base_url="http://expensive.local",
                    model="q1",
                    tier="quality",
                    input_cost_per_1m=5.0,
                    output_cost_per_1m=15.0,
                    initial_latency_ms=10.0,
                ),
                BackendConfig(
                    name="cheap-fast",
                    base_url="http://cheap.local",
                    model="f1",
                    tier="fast",
                    input_cost_per_1m=0.10,
                    output_cost_per_1m=0.30,
                    initial_latency_ms=20.0,
                ),
            ],
            http_client=client,
        )
        _, chosen, _ = await router.route_chat_completion(
            {"messages": [{"role": "user", "content": "hi"}]},
            tier="fast",
            max_cost_per_1m=0.50,
        )
        assert chosen == "cheap-fast"

        failing_router = MultiUpstreamRouter(
            [
                BackendConfig(
                    name="dead-1",
                    base_url="http://fail1.local",
                    model="m",
                )
            ],
            http_client=client,
        )
        with pytest.raises(NoHealthyBackendError):
            await failing_router.route_chat_completion(
                {"messages": [{"role": "user", "content": "hi"}]}
            )
