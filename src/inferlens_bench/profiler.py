"""Async SSE streaming profiler and built-in local_sse_reference_server.

Measures exact TTFT (Time-to-First-Token), ITL (Inter-Token Latency p50/p95/p99),
end-to-end latency, aggregate tokens/sec throughput, and $/1M tokens across
concurrent load levels against any OpenAI-compatible endpoint or the built-in
local_sse_reference_server.
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import socket
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse


@dataclass
class LocalSSEReferenceConfig:
    """Physics parameters for the deterministic local_sse_reference_server."""

    model_name: str = "local-reference-llm"
    base_prefill_ms: float = 18.0
    prefill_ms_per_concurrent: float = 4.5
    base_decode_itl_ms: float = 6.0
    decode_ms_per_concurrent: float = 0.85
    jitter_fraction: float = 0.05
    fault_rate: float = 0.0
    fault_status_code: int = 503
    seed: int = 42


def create_local_sse_reference_app(
    config: LocalSSEReferenceConfig | None = None,
) -> FastAPI:
    """Create a realistic local OpenAI-compatible SSE server with queueing physics."""
    cfg = config or LocalSSEReferenceConfig()
    rng = random.Random(cfg.seed)
    app = FastAPI(title="InferLens Local SSE Reference Server")
    state = {"in_flight": 0, "requests_served": 0, "faults_injected": 0}

    sample_vocab = [
        "Tokens", " stream", " across", " paged", " KV", " blocks", " with", " bounded",
        " latency", " under", " continuous", " batching", " while", " HBM", " bandwidth",
        " sets", " the", " decode", " roofline", " ceiling.",
    ]

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "source": "local_sse_reference_server",
            "model": cfg.model_name,
            **state,
        }

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> Any:
        body = await request.json()
        stream = bool(body.get("stream", False))
        max_tokens = max(1, min(int(body.get("max_tokens", 32)), 512))
        model = str(body.get("model") or cfg.model_name)
        messages = body.get("messages") or []
        prompt_chars = sum(len(str(m.get("content", ""))) for m in messages)
        prompt_tokens = max(8, prompt_chars // 4)

        state["requests_served"] += 1
        if cfg.fault_rate > 0.0 and rng.random() < cfg.fault_rate:
            state["faults_injected"] += 1
            raise HTTPException(
                status_code=cfg.fault_status_code,
                detail="Simulated upstream overload from local_sse_reference_server",
            )

        completion_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        created = int(time.time())

        if not stream:
            state["in_flight"] += 1
            try:
                conc = state["in_flight"]
                prefill_s = (cfg.base_prefill_ms + cfg.prefill_ms_per_concurrent * (conc - 1)) / 1000.0
                itl_s = (cfg.base_decode_itl_ms + cfg.decode_ms_per_concurrent * (conc - 1)) / 1000.0
                await asyncio.sleep(prefill_s + itl_s * max_tokens)
                text = "".join(sample_vocab[i % len(sample_vocab)] for i in range(max_tokens))
                return JSONResponse(
                    {
                        "id": completion_id,
                        "object": "chat.completion",
                        "created": created,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": text},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {
                            "prompt_tokens": prompt_tokens,
                            "completion_tokens": max_tokens,
                            "total_tokens": prompt_tokens + max_tokens,
                        },
                    }
                )
            finally:
                state["in_flight"] = max(0, state["in_flight"] - 1)

        async def event_stream() -> AsyncIterator[bytes]:
            state["in_flight"] += 1
            try:
                conc = state["in_flight"]
                jitter = 1.0 + rng.uniform(-cfg.jitter_fraction, cfg.jitter_fraction)
                prefill_s = max(
                    0.001,
                    (cfg.base_prefill_ms + cfg.prefill_ms_per_concurrent * (conc - 1)) * jitter / 1000.0,
                )
                await asyncio.sleep(prefill_s)

                for idx in range(max_tokens):
                    if idx > 0:
                        live_conc = max(1, state["in_flight"])
                        step_jitter = 1.0 + rng.uniform(-cfg.jitter_fraction, cfg.jitter_fraction)
                        itl_s = max(
                            0.0005,
                            (cfg.base_decode_itl_ms + cfg.decode_ms_per_concurrent * (live_conc - 1))
                            * step_jitter
                            / 1000.0,
                        )
                        await asyncio.sleep(itl_s)

                    token_str = sample_vocab[idx % len(sample_vocab)]
                    chunk = {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"content": token_str},
                                "finish_reason": None,
                            }
                        ],
                    }
                    yield f"data: {json.dumps(chunk)}\n\n".encode()

                final_chunk = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": max_tokens,
                        "total_tokens": prompt_tokens + max_tokens,
                    },
                }
                yield f"data: {json.dumps(final_chunk)}\n\n".encode()
                yield b"data: [DONE]\n\n"
            finally:
                state["in_flight"] = max(0, state["in_flight"] - 1)

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    return app


def _find_free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


class LocalSSEReferenceServer:
    """Async context manager running local_sse_reference_server on an ephemeral port."""

    def __init__(self, config: LocalSSEReferenceConfig | None = None, host: str = "127.0.0.1") -> None:
        self.config = config or LocalSSEReferenceConfig()
        self.host = host
        self.port = _find_free_port(host)
        self.app = create_local_sse_reference_app(self.config)
        self._server: uvicorn.Server | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def completions_url(self) -> str:
        return f"{self.base_url}/v1/chat/completions"

    async def __aenter__(self) -> LocalSSEReferenceServer:  # noqa: PYI034
        uv_cfg = uvicorn.Config(
            self.app,
            host=self.host,
            port=self.port,
            log_level="error",
            access_log=False,
        )
        self._server = uvicorn.Server(uv_cfg)
        self._task = asyncio.create_task(self._server.serve())
        deadline = time.perf_counter() + 5.0
        while not self._server.started:
            if time.perf_counter() > deadline:
                raise TimeoutError("local_sse_reference_server failed to start in 5s")
            await asyncio.sleep(0.02)
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._task is not None:
            await self._task


@dataclass
class RequestTrace:
    ttft_ms: float | None
    e2e_ms: float
    itl_samples_ms: list[float] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    status_code: int = 0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.status_code == 200 and self.ttft_ms is not None


@dataclass
class ConcurrencyLevelSummary:
    source: str  # "local_sse_reference_server" | "live_external_endpoint"
    endpoint: str
    model: str
    concurrency: int
    requests_total: int
    requests_ok: int
    requests_failed: int
    error_rate: float
    ttft_p50_ms: float
    ttft_p95_ms: float
    ttft_p99_ms: float
    itl_p50_ms: float
    itl_p95_ms: float
    itl_p99_ms: float
    e2e_p50_ms: float
    e2e_p95_ms: float
    throughput_tok_s: float
    cost_per_1m_tokens_usd: float
    total_prompt_tokens: int
    total_output_tokens: int
    wall_time_s: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def percentile(values: Sequence[float], pct: float) -> float:
    """Linear-interpolation percentile (pct in [0, 100])."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return float(ordered[lo])
    weight = rank - lo
    return float(ordered[lo] * (1.0 - weight) + ordered[hi] * weight)


async def profile_single_request(
    client: httpx.AsyncClient,
    endpoint: str,
    *,
    model: str,
    prompt: str,
    max_tokens: int = 32,
    api_key: str = "",
    timeout_s: float = 60.0,
) -> RequestTrace:
    """Send one streaming chat completion request and measure exact TTFT & ITL."""
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "stream": True,
    }

    t_start = time.perf_counter()
    ttft_ms: float | None = None
    last_tok_ts: float | None = None
    itl_samples: list[float] = []
    prompt_tokens = max(8, len(prompt) // 4)
    completion_tokens = 0
    status_code = 0

    try:
        async with client.stream(
            "POST", endpoint, json=payload, headers=headers, timeout=timeout_s
        ) as resp:
            status_code = resp.status_code
            if status_code != 200:
                body_bytes = await resp.aread()
                e2e_ms = (time.perf_counter() - t_start) * 1000.0
                return RequestTrace(
                    ttft_ms=None,
                    e2e_ms=e2e_ms,
                    status_code=status_code,
                    error=f"HTTP {status_code}: {body_bytes.decode('utf-8', errors='replace')[:160]}",
                )

            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    event = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                if "usage" in event and isinstance(event["usage"], dict):
                    prompt_tokens = int(event["usage"].get("prompt_tokens", prompt_tokens))
                    if event["usage"].get("completion_tokens"):
                        completion_tokens = int(event["usage"]["completion_tokens"])

                choices = event.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    now = time.perf_counter()
                    if ttft_ms is None:
                        ttft_ms = (now - t_start) * 1000.0
                    elif last_tok_ts is not None:
                        itl_samples.append((now - last_tok_ts) * 1000.0)
                    last_tok_ts = now
                    completion_tokens += 1

        e2e_ms = (time.perf_counter() - t_start) * 1000.0
        return RequestTrace(
            ttft_ms=ttft_ms,
            e2e_ms=e2e_ms,
            itl_samples_ms=itl_samples,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            status_code=status_code,
            error=None if ttft_ms is not None else "No content tokens received in SSE stream",
        )
    except (httpx.HTTPError, OSError, asyncio.TimeoutError) as exc:
        e2e_ms = (time.perf_counter() - t_start) * 1000.0
        return RequestTrace(
            ttft_ms=ttft_ms,
            e2e_ms=e2e_ms,
            itl_samples_ms=itl_samples,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            status_code=status_code,
            error=f"{type(exc).__name__}: {exc}",
        )


def summarize_traces(
    traces: Sequence[RequestTrace],
    *,
    source: str,
    endpoint: str,
    model: str,
    concurrency: int,
    wall_time_s: float,
    input_cost_per_1m: float = 0.20,
    output_cost_per_1m: float = 0.60,
) -> ConcurrencyLevelSummary:
    ok_traces = [t for t in traces if t.ok]
    ttfts = [t.ttft_ms for t in ok_traces if t.ttft_ms is not None]
    itls = [sample for t in ok_traces for sample in t.itl_samples_ms]
    e2es = [t.e2e_ms for t in ok_traces]

    total_prompt = sum(t.prompt_tokens for t in ok_traces)
    total_output = sum(t.completion_tokens for t in ok_traces)
    total_tokens = total_prompt + total_output

    total_cost_usd = (
        (total_prompt / 1_000_000.0) * input_cost_per_1m
        + (total_output / 1_000_000.0) * output_cost_per_1m
    )
    blended_per_1m = (total_cost_usd / total_tokens * 1_000_000.0) if total_tokens > 0 else 0.0
    throughput = (total_output / wall_time_s) if wall_time_s > 0 else 0.0

    total = len(traces)
    ok_count = len(ok_traces)
    failed = total - ok_count

    return ConcurrencyLevelSummary(
        source=source,
        endpoint=endpoint,
        model=model,
        concurrency=concurrency,
        requests_total=total,
        requests_ok=ok_count,
        requests_failed=failed,
        error_rate=round(failed / total, 4) if total > 0 else 0.0,
        ttft_p50_ms=round(percentile(ttfts, 50), 2),
        ttft_p95_ms=round(percentile(ttfts, 95), 2),
        ttft_p99_ms=round(percentile(ttfts, 99), 2),
        itl_p50_ms=round(percentile(itls, 50), 2),
        itl_p95_ms=round(percentile(itls, 95), 2),
        itl_p99_ms=round(percentile(itls, 99), 2),
        e2e_p50_ms=round(percentile(e2es, 50), 2),
        e2e_p95_ms=round(percentile(e2es, 95), 2),
        throughput_tok_s=round(throughput, 2),
        cost_per_1m_tokens_usd=round(blended_per_1m, 4),
        total_prompt_tokens=total_prompt,
        total_output_tokens=total_output,
        wall_time_s=round(wall_time_s, 3),
    )


async def run_profile_sweep(
    *,
    endpoint: str,
    model: str,
    source: str,
    concurrency_levels: Sequence[int] = (1, 4, 8, 16),
    requests_per_level: int = 16,
    max_tokens: int = 32,
    prompt: str = "Explain how PagedAttention reduces KV-cache fragmentation in LLM serving.",
    api_key: str = "",
    input_cost_per_1m: float = 0.20,
    output_cost_per_1m: float = 0.60,
    timeout_s: float = 60.0,
    http_client: httpx.AsyncClient | None = None,
) -> list[ConcurrencyLevelSummary]:
    """Run an async SSE profiling sweep across concurrency levels."""
    owns_client = http_client is None
    limits = httpx.Limits(
        max_connections=max(concurrency_levels) * 2 + 8, max_keepalive_connections=32
    )
    is_loopback = any(h in endpoint for h in ("127.0.0.1", "localhost", "[::1]"))
    client = http_client or httpx.AsyncClient(limits=limits, trust_env=not is_loopback)
    summaries: list[ConcurrencyLevelSummary] = []

    try:
        for conc in concurrency_levels:
            sem = asyncio.Semaphore(conc)
            num_requests = max(conc, requests_per_level)

            async def _worker(limiter: asyncio.Semaphore = sem) -> RequestTrace:
                async with limiter:
                    return await profile_single_request(
                        client,
                        endpoint,
                        model=model,
                        prompt=prompt,
                        max_tokens=max_tokens,
                        api_key=api_key,
                        timeout_s=timeout_s,
                    )

            t0 = time.perf_counter()
            traces = await asyncio.gather(*(_worker() for _ in range(num_requests)))
            wall_s = time.perf_counter() - t0
            summaries.append(
                summarize_traces(
                    traces,
                    source=source,
                    endpoint=endpoint,
                    model=model,
                    concurrency=conc,
                    wall_time_s=wall_s,
                    input_cost_per_1m=input_cost_per_1m,
                    output_cost_per_1m=output_cost_per_1m,
                )
            )
    finally:
        if owns_client:
            await client.aclose()

    return summaries


async def run_local_reference_benchmark(
    *,
    concurrency_levels: Sequence[int] = (1, 4, 8, 16),
    requests_per_level: int = 16,
    max_tokens: int = 32,
    server_config: LocalSSEReferenceConfig | None = None,
    input_cost_per_1m: float = 0.20,
    output_cost_per_1m: float = 0.60,
) -> list[ConcurrencyLevelSummary]:
    """Spin up local_sse_reference_server and sweep TTFT/ITL/throughput."""
    cfg = server_config or LocalSSEReferenceConfig()
    async with LocalSSEReferenceServer(cfg) as srv:
        return await run_profile_sweep(
            endpoint=srv.completions_url,
            model=cfg.model_name,
            source="local_sse_reference_server",
            concurrency_levels=concurrency_levels,
            requests_per_level=requests_per_level,
            max_tokens=max_tokens,
            input_cost_per_1m=input_cost_per_1m,
            output_cost_per_1m=output_cost_per_1m,
        )
