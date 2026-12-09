"""EWMA latency-aware multi-upstream LLM router.

Features:
- Per-backend CircuitBreaker (CLOSED / OPEN / HALF_OPEN)
- Per-backend TokenBucket rate limiter
- Priority queue admission controller (HIGH / NORMAL / LOW)
- Cost-aware routing tiers (fast / balanced / quality)
- Automated failover on HTTP 429, 5xx, and timeouts (both JSON and SSE streaming)
"""

from __future__ import annotations

import asyncio
import enum
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx


class CircuitState(str, enum.Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class Priority(int, enum.Enum):
    HIGH = 0
    NORMAL = 1
    LOW = 2


class NoHealthyBackendError(RuntimeError):
    """Raised when all candidate backends are unavailable, rate-limited, or failed."""


class RetryableUpstreamError(RuntimeError):
    """Internal exception for retryable HTTP 429/5xx/timeout errors."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class BackendConfig:
    name: str
    base_url: str
    model: str
    api_key: str = ""
    tier: str = "balanced"  # fast | balanced | quality
    input_cost_per_1m: float = 0.20
    output_cost_per_1m: float = 0.60
    rate_limit_rps: float = 50.0
    rate_limit_burst: float = 50.0
    timeout_s: float = 30.0
    circuit_failure_threshold: int = 3
    circuit_recovery_timeout_s: float = 15.0
    circuit_half_open_max_calls: int = 1
    ewma_alpha: float = 0.30
    initial_latency_ms: float = 50.0

    @property
    def blended_cost_per_1m(self) -> float:
        # Standard 3:1 input:output blended token cost proxy
        return 0.75 * self.input_cost_per_1m + 0.25 * self.output_cost_per_1m


class CircuitBreaker:
    """Per-backend 3-state circuit breaker (closed -> open -> half-open -> closed)."""

    def __init__(
        self,
        failure_threshold: int = 3,
        recovery_timeout_s: float = 15.0,
        half_open_max_calls: int = 1,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = max(1, failure_threshold)
        self.recovery_timeout_s = max(0.01, recovery_timeout_s)
        self.half_open_max_calls = max(1, half_open_max_calls)
        self._clock = clock
        self._state: CircuitState = CircuitState.CLOSED
        self._failure_count: int = 0
        self._opened_at: float | None = None
        self._half_open_inflight: int = 0

    @property
    def state(self) -> CircuitState:
        if (
            self._state == CircuitState.OPEN
            and self._opened_at is not None
            and (self._clock() - self._opened_at) >= self.recovery_timeout_s
        ):
            self._state = CircuitState.HALF_OPEN
            self._half_open_inflight = 0
        return self._state

    def allow_request(self) -> bool:
        st = self.state
        if st == CircuitState.CLOSED:
            return True
        if st == CircuitState.OPEN:
            return False
        # HALF_OPEN
        if self._half_open_inflight < self.half_open_max_calls:
            self._half_open_inflight += 1
            return True
        return False

    def record_success(self) -> None:
        self._failure_count = 0
        self._opened_at = None
        self._half_open_inflight = 0
        self._state = CircuitState.CLOSED

    def record_failure(self) -> None:
        st = self.state
        if st == CircuitState.HALF_OPEN:
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
            self._half_open_inflight = 0
            return

        self._failure_count += 1
        if self._failure_count >= self.failure_threshold:
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
            self._half_open_inflight = 0

    def snapshot(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "failure_count": self._failure_count,
            "failure_threshold": self.failure_threshold,
            "recovery_timeout_s": self.recovery_timeout_s,
        }


class TokenBucket:
    """Monotonic token-bucket rate limiter."""

    def __init__(
        self,
        rate_rps: float,
        capacity: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.rate_rps = max(0.001, rate_rps)
        self.capacity = max(1.0, capacity)
        self._clock = clock
        self._tokens = self.capacity
        self._last_refill = self._clock()

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._last_refill)
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.rate_rps)
            self._last_refill = now

    def try_acquire(self, tokens: float = 1.0) -> bool:
        self._refill()
        if self._tokens >= tokens:
            self._tokens -= tokens
            return True
        return False

    @property
    def available_tokens(self) -> float:
        self._refill()
        return self._tokens


class PriorityAdmissionQueue:
    """Priority-ordered concurrency gate (HIGH admitted before NORMAL before LOW)."""

    def __init__(self, max_concurrent: int = 64) -> None:
        self.max_concurrent = max(1, max_concurrent)
        self._active = 0
        self._seq = 0
        self._waiters: list[tuple[int, int, asyncio.Future[None]]] = []
        self._lock = asyncio.Lock()

    async def acquire(self, priority: Priority = Priority.NORMAL) -> None:
        fut: asyncio.Future[None] | None = None
        async with self._lock:
            if self._active < self.max_concurrent:
                self._active += 1
                return
            loop = asyncio.get_running_loop()
            fut = loop.create_future()
            self._seq += 1
            self._waiters.append((int(priority), self._seq, fut))
            self._waiters.sort(key=lambda item: (item[0], item[1]))
        await fut

    async def release(self) -> None:
        async with self._lock:
            while self._waiters:
                _, _, fut = self._waiters.pop(0)
                if not fut.done():
                    fut.set_result(None)
                    return
            self._active = max(0, self._active - 1)

    @property
    def active_count(self) -> int:
        return self._active

    @property
    def queued_count(self) -> int:
        return len(self._waiters)


@dataclass
class BackendRuntime:
    config: BackendConfig
    breaker: CircuitBreaker
    limiter: TokenBucket
    ewma_latency_ms: float
    in_flight: int = 0
    total_requests: int = 0
    total_successes: int = 0
    total_failures: int = 0
    total_rate_limited: int = 0
    total_failovers_from: int = 0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    last_error: str | None = None
    last_status_code: int | None = None
    _ewma_initialized: bool = field(default=False, repr=False)

    def observe_latency(self, latency_ms: float) -> None:
        if not self._ewma_initialized:
            self.ewma_latency_ms = latency_ms
            self._ewma_initialized = True
        else:
            alpha = self.config.ewma_alpha
            self.ewma_latency_ms = alpha * latency_ms + (1.0 - alpha) * self.ewma_latency_ms

    def score(self, cost_weight: float = 25.0, inflight_penalty: float = 0.20) -> float:
        load_factor = 1.0 + inflight_penalty * self.in_flight
        return self.ewma_latency_ms * load_factor + cost_weight * self.config.blended_cost_per_1m

    def snapshot(self) -> dict[str, Any]:
        return {
            "name": self.config.name,
            "base_url": self.config.base_url,
            "model": self.config.model,
            "tier": self.config.tier,
            "input_cost_per_1m": self.config.input_cost_per_1m,
            "output_cost_per_1m": self.config.output_cost_per_1m,
            "blended_cost_per_1m": round(self.config.blended_cost_per_1m, 4),
            "ewma_latency_ms": round(self.ewma_latency_ms, 2),
            "in_flight": self.in_flight,
            "circuit": self.breaker.snapshot(),
            "rate_limit_available": round(self.limiter.available_tokens, 2),
            "total_requests": self.total_requests,
            "total_successes": self.total_successes,
            "total_failures": self.total_failures,
            "total_rate_limited": self.total_rate_limited,
            "total_failovers_from": self.total_failovers_from,
            "last_error": self.last_error,
            "last_status_code": self.last_status_code,
        }


class MultiUpstreamRouter:
    """Latency- and cost-aware multi-upstream router with automated failover."""

    RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})

    def __init__(
        self,
        backends: list[BackendConfig],
        *,
        max_concurrent: int = 64,
        cost_weight: float = 25.0,
        inflight_penalty: float = 0.20,
        clock: Callable[[], float] = time.monotonic,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not backends:
            raise ValueError("MultiUpstreamRouter requires at least one backend")
        self._clock = clock
        self.cost_weight = cost_weight
        self.inflight_penalty = inflight_penalty
        self.admission = PriorityAdmissionQueue(max_concurrent=max_concurrent)
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient()
        self.backends: dict[str, BackendRuntime] = {}
        for cfg in backends:
            self.backends[cfg.name] = BackendRuntime(
                config=cfg,
                breaker=CircuitBreaker(
                    failure_threshold=cfg.circuit_failure_threshold,
                    recovery_timeout_s=cfg.circuit_recovery_timeout_s,
                    half_open_max_calls=cfg.circuit_half_open_max_calls,
                    clock=clock,
                ),
                limiter=TokenBucket(
                    rate_rps=cfg.rate_limit_rps,
                    capacity=cfg.rate_limit_burst,
                    clock=clock,
                ),
                ewma_latency_ms=cfg.initial_latency_ms,
            )
        self.total_routed_requests = 0
        self.total_failovers = 0

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def rank_candidates(
        self,
        *,
        tier: str | None = None,
        max_cost_per_1m: float | None = None,
        exclude: set[str] | None = None,
    ) -> list[BackendRuntime]:
        """Return candidate backends ordered by EWMA latency + load + cost score."""
        excluded = exclude or set()
        candidates: list[BackendRuntime] = []
        for rt in self.backends.values():
            if rt.config.name in excluded:
                continue
            if tier and rt.config.tier != tier:
                continue
            if max_cost_per_1m is not None and rt.config.blended_cost_per_1m > max_cost_per_1m:
                continue
            candidates.append(rt)

        # Fallback: if tier filter yielded no candidates, consider all non-excluded backends
        if not candidates and tier:
            candidates = [
                rt for rt in self.backends.values() if rt.config.name not in excluded
            ]

        candidates.sort(
            key=lambda rt: rt.score(
                cost_weight=self.cost_weight,
                inflight_penalty=self.inflight_penalty,
            )
        )
        return candidates

    def _build_headers(self, cfg: BackendConfig) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        return headers

    def _endpoint_url(self, cfg: BackendConfig) -> str:
        base = cfg.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        if base.endswith("/v1"):
            return f"{base}/chat/completions"
        return f"{base}/v1/chat/completions"

    async def route_chat_completion(
        self,
        payload: dict[str, Any],
        *,
        tier: str | None = None,
        max_cost_per_1m: float | None = None,
        priority: Priority = Priority.NORMAL,
    ) -> tuple[dict[str, Any], str, float]:
        """Route a non-streaming chat completion with automated failover.

        Returns: (response_json, chosen_backend_name, latency_ms)
        """
        await self.admission.acquire(priority)
        try:
            self.total_routed_requests += 1
            tried: set[str] = set()
            errors: list[str] = []

            while True:
                candidates = self.rank_candidates(
                    tier=tier, max_cost_per_1m=max_cost_per_1m, exclude=tried
                )
                if not candidates:
                    raise NoHealthyBackendError(
                        f"All backends exhausted. Errors: {'; '.join(errors) or 'none eligible'}"
                    )

                rt = candidates[0]
                tried.add(rt.config.name)

                if not rt.breaker.allow_request():
                    errors.append(f"{rt.config.name}: circuit {rt.breaker.state.value}")
                    continue

                if not rt.limiter.try_acquire(1.0):
                    rt.total_rate_limited += 1
                    errors.append(f"{rt.config.name}: rate limited")
                    continue

                req_body = dict(payload)
                req_body["stream"] = False
                req_body.setdefault("model", rt.config.model)

                rt.total_requests += 1
                rt.in_flight += 1
                t0 = time.perf_counter()
                try:
                    resp = await self._client.post(
                        self._endpoint_url(rt.config),
                        json=req_body,
                        headers=self._build_headers(rt.config),
                        timeout=rt.config.timeout_s,
                    )
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    rt.last_status_code = resp.status_code

                    if resp.status_code in self.RETRYABLE_STATUS_CODES:
                        rt.total_failures += 1
                        rt.total_failovers_from += 1
                        rt.last_error = f"HTTP {resp.status_code}"
                        rt.breaker.record_failure()
                        self.total_failovers += 1
                        errors.append(f"{rt.config.name}: HTTP {resp.status_code}")
                        continue

                    resp.raise_for_status()
                    data = resp.json()
                    rt.total_successes += 1
                    rt.last_error = None
                    rt.observe_latency(elapsed_ms)
                    rt.breaker.record_success()

                    usage = data.get("usage") or {}
                    rt.total_prompt_tokens += int(usage.get("prompt_tokens", 0))
                    rt.total_completion_tokens += int(usage.get("completion_tokens", 0))
                    return data, rt.config.name, elapsed_ms

                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    rt.total_failures += 1
                    rt.total_failovers_from += 1
                    rt.last_error = str(exc)
                    rt.breaker.record_failure()
                    self.total_failovers += 1
                    errors.append(f"{rt.config.name}: {type(exc).__name__}")
                    continue
                finally:
                    rt.in_flight = max(0, rt.in_flight - 1)
        finally:
            await self.admission.release()

    async def route_chat_completion_stream(
        self,
        payload: dict[str, Any],
        *,
        tier: str | None = None,
        max_cost_per_1m: float | None = None,
        priority: Priority = Priority.NORMAL,
    ) -> tuple[str, AsyncIterator[bytes]]:
        """Open a streaming SSE upstream response with failover before first byte.

        Returns: (chosen_backend_name, async_byte_iterator)
        """
        await self.admission.acquire(priority)
        self.total_routed_requests += 1
        tried: set[str] = set()
        errors: list[str] = []

        while True:
            candidates = self.rank_candidates(
                tier=tier, max_cost_per_1m=max_cost_per_1m, exclude=tried
            )
            if not candidates:
                await self.admission.release()
                raise NoHealthyBackendError(
                    f"All streaming backends exhausted. Errors: {'; '.join(errors) or 'none'}"
                )

            rt = candidates[0]
            tried.add(rt.config.name)

            if not rt.breaker.allow_request():
                errors.append(f"{rt.config.name}: circuit {rt.breaker.state.value}")
                continue

            if not rt.limiter.try_acquire(1.0):
                rt.total_rate_limited += 1
                errors.append(f"{rt.config.name}: rate limited")
                continue

            req_body = dict(payload)
            req_body["stream"] = True
            req_body.setdefault("model", rt.config.model)

            rt.total_requests += 1
            rt.in_flight += 1
            t0 = time.perf_counter()

            req = self._client.build_request(
                "POST",
                self._endpoint_url(rt.config),
                json=req_body,
                headers=self._build_headers(rt.config),
                timeout=rt.config.timeout_s,
            )
            try:
                resp = await self._client.send(req, stream=True)
                rt.last_status_code = resp.status_code
                if resp.status_code in self.RETRYABLE_STATUS_CODES:
                    await resp.aclose()
                    rt.in_flight = max(0, rt.in_flight - 1)
                    rt.total_failures += 1
                    rt.total_failovers_from += 1
                    rt.last_error = f"HTTP {resp.status_code}"
                    rt.breaker.record_failure()
                    self.total_failovers += 1
                    errors.append(f"{rt.config.name}: HTTP {resp.status_code}")
                    continue

                if resp.status_code >= 400:
                    await resp.aclose()
                    rt.in_flight = max(0, rt.in_flight - 1)
                    rt.total_failures += 1
                    rt.last_error = f"HTTP {resp.status_code}"
                    await self.admission.release()
                    resp.raise_for_status()

            except (httpx.TimeoutException, httpx.TransportError) as exc:
                rt.in_flight = max(0, rt.in_flight - 1)
                rt.total_failures += 1
                rt.total_failovers_from += 1
                rt.last_error = str(exc)
                rt.breaker.record_failure()
                self.total_failovers += 1
                errors.append(f"{rt.config.name}: {type(exc).__name__}")
                continue

            async def _stream_body(
                response: httpx.Response = resp,
                runtime: BackendRuntime = rt,
                start_ts: float = t0,
            ) -> AsyncIterator[bytes]:
                first_chunk = True
                try:
                    async for chunk in response.aiter_bytes():
                        if first_chunk and chunk:
                            first_chunk = False
                            ttft_ms = (time.perf_counter() - start_ts) * 1000.0
                            runtime.observe_latency(ttft_ms)
                        yield chunk
                    runtime.total_successes += 1
                    runtime.last_error = None
                    runtime.breaker.record_success()
                except Exception as exc:
                    runtime.total_failures += 1
                    runtime.last_error = str(exc)
                    runtime.breaker.record_failure()
                    raise
                finally:
                    await response.aclose()
                    runtime.in_flight = max(0, runtime.in_flight - 1)
                    await self.admission.release()

            return rt.config.name, _stream_body()

    def get_backends_status(self) -> list[dict[str, Any]]:
        return [rt.snapshot() for rt in self.backends.values()]

    def get_metrics_snapshot(self) -> dict[str, Any]:
        return {
            "total_routed_requests": self.total_routed_requests,
            "total_failovers": self.total_failovers,
            "admission_active": self.admission.active_count,
            "admission_queued": self.admission.queued_count,
            "backends": self.get_backends_status(),
        }
