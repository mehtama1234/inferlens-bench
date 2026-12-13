# InferLens Bench

[![CI](https://github.com/mehtama1234/inferlens-bench/actions/workflows/ci.yml/badge.svg)](https://github.com/mehtama1234/inferlens-bench/actions/workflows/ci.yml)

[Portfolio Hub](https://mehtama1234.github.io/ai-engineering-portfolio/) · [Flagship Showcase](https://mehtama1234.github.io/ai-engineering-portfolio/flagships.html) · [12-Slide Deck](https://mehtama1234.github.io/ai-engineering-portfolio/deck.html) · [1-Page Brief](https://mehtama1234.github.io/ai-engineering-portfolio/one-pager.html) · [Live Production Mesh](https://github.com/mehtama1234/ai-platform-mesh)

**Area 04: Inference & Serving — Multi-Upstream LLM Router, Streaming TTFT/ITL Profiler, KV-Cache Roofline Planner, and Serving Benchmark Suite.**

InferLens Bench is a standalone Python package for operating and benchmarking OpenAI-compatible LLM inference backends (`vLLM`, `SGLang`, `llama.cpp`, `Ollama`, or hosted APIs). It combines a latency- and cost-aware routing gateway, an async Server-Sent Events (SSE) profiler, and an analytical KV-cache/roofline calculator to validate live measurements against hardware ceilings.

---

## Architecture

| Module | Purpose |
|---|---|
| `src/inferlens_bench/router.py` | EWMA latency-aware multi-upstream router with per-backend 3-state circuit breaker (`closed` / `open` / `half_open`), monotonic token-bucket rate limiter, priority admission queue (`high` / `normal` / `low`), cost-aware routing tiers (`fast` / `balanced` / `quality`), and automated failover on HTTP 429/5xx/timeouts (JSON requests, and SSE streams before the first byte; mid-stream errors are not failed over). |
| `src/inferlens_bench/profiler.py` | Async SSE streaming profiler (`httpx.AsyncClient`) measuring exact **TTFT**, **ITL (p50/p95/p99)**, **E2E latency**, **tokens/sec throughput**, and **$/1M tokens** across concurrency sweeps (`1, 4, 8, 16`). Includes `local_sse_reference_server` with configurable prefill/decode queueing and 503 fault injection. |
| `src/inferlens_bench/kv_model.py` | Analytical KV-cache memory planner (MHA/GQA/MQA/MLA, FP16/BF16/FP8/INT4, PagedAttention block fragmentation) and GPU roofline calculator (compute vs. HBM bandwidth ridge point, theoretical TTFT/ITL floors). |
| `src/inferlens_bench/gateway.py` | FastAPI OpenAI-compatible gateway (`POST /v1/chat/completions`, `GET /v1/backends`, `GET /v1/metrics`, `POST /v1/kv-plan`, `GET /health`) and a zero-CDN Signal-Desk Serving & Pareto Dashboard at `GET /`. |
| `src/inferlens_bench/cli.py` | CLI entry point (`inferlens-bench serve`, `inferlens-bench profile`, `inferlens-bench kv-plan`). |
| `configs/` | Reproducible serving launch recipes for `vLLM` (2x H100 SXM FP8, L4 24GB AWQ), `SGLang` (A100 80GB MLA), and local CPU (`llama.cpp` / `local_sse_reference_server`). |

---

## Quick Start

```bash
uv venv
uv pip install -e ".[dev]"

# Run unit, circuit-breaker failover, SSE profiler, KV-cache, and FastAPI tests
pytest -q
```

### 1. Start the Routing Gateway & Signal-Desk Dashboard

```bash
inferlens-bench serve --host 127.0.0.1 --port 8080
# Open http://127.0.0.1:8080/ for live backend health, Pareto view, and KV planner
```

Configure custom upstreams via `INFERLENS_BACKENDS_JSON` (JSON list of `BackendConfig` objects) and steer requests with optional headers:
- `X-InferLens-Tier: fast | balanced | quality` (the default backends define only `fast` and `balanced`; a tier with no matching backend falls back to all backends)
- `X-InferLens-Priority: high | normal | low`
- `X-InferLens-Max-Cost: 0.50` (USD blended per 1M tokens)

### 2. Analytical KV-Cache & GPU Roofline Plan

```bash
inferlens-bench kv-plan \
  --model llama-3.1-70b \
  --gpu h100-sxm-2x \
  --seq-len 8192 \
  --batch-size 16 \
  --weight-dtype fp8 \
  --kv-dtype fp8
```

Sample output:

```text
Model: meta-llama/Llama-3.1-70B-Instruct (GQA, weights=fp8, kv=fp8)
Hardware: 2x NVIDIA H100 SXM5 80GB (usable VRAM=144.00 GiB, ridge=590.8 FLOPs/B)
KV Cache: 163840 B/tok | Logical=1280.00 MiB/seq | Allocated=1280.00 MiB/seq (512 blocks, 0.00% waste)
Capacity: Weights=65.75 GiB | KV Budget=76.75 GiB | Batch(16)=20.00 GiB | Max Concurrent=61 | Fits=True
Roofline: Prefill=compute_bound (AI=25125.4, TTFT floor=584.49 ms) | Decode=memory_bound (AI=24.54, ITL floor=13.74 ms, ceiling=1164.3 tok/s)
```

---

## Reference Benchmark Results

### A. `local_sse_reference_server` (Deterministic Local Reference Sweep)

Reported from a developer run (Windows, Python 3.12, loopback TCP uvicorn SSE server); the run's JSON output is not committed to this repo, so re-run with `--json-out` to reproduce:

```bash
inferlens-bench profile --mode local --concurrency 1,4,8,16 --requests 16 --max-tokens 32
```

| Source | Concurrency | OK / Total | TTFT p50 | TTFT p95 | ITL p50 | ITL p95 | ITL p99 | E2E p50 | Throughput | Blended Cost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `local_sse_reference_server` | 1 | 16/16 | 51.40 ms | 103.73 ms | 0.68 ms | 1.20 ms | 1.76 ms | 91.09 ms | 324.81 tok/s | \$0.456/1M |
| `local_sse_reference_server` | 4 | 16/16 | 168.87 ms | 996.25 ms | 2.73 ms | 7.77 ms | 18.77 ms | 333.95 ms | 215.38 tok/s | \$0.456/1M |
| `local_sse_reference_server` | 8 | 16/16 | 298.51 ms | 388.22 ms | 6.62 ms | 28.30 ms | 125.09 ms | 675.22 ms | 318.50 tok/s | \$0.456/1M |
| `local_sse_reference_server` | 16 | 16/16 | 545.11 ms | 641.18 ms | 30.00 ms | 56.02 ms | 90.78 ms | 1522.73 ms | 249.66 tok/s | \$0.456/1M |

> **Provenance note:** All rows above are measured directly against the built-in `local_sse_reference_server` over loopback HTTP/SSE to validate client-side timing, queueing sensitivity, and concurrency sweep mechanics without requiring a remote GPU cluster.

### B. `live_external_endpoint` (vLLM / SGLang / Ollama / OpenAI)

To profile a live GPU serving deployment or external API, pass `--mode live-api`:

```bash
inferlens-bench profile \
  --mode live-api \
  --url http://127.0.0.1:8000/v1/chat/completions \
  --model meta-llama/Llama-3.1-70B-Instruct \
  --concurrency 1,4,8,16 \
  --requests 16 \
  --max-tokens 128 \
  --json-out bench_results/live_h100.json
```

See `configs/` for launch parameters targeting:
- `configs/vllm_h100_llama3_70b_fp8.json` — 2x H100 SXM5 80GB (`vLLM`, FP8 weights + FP8 KV cache)
- `configs/sglang_a100_mla.json` — 1x A100 SXM4 80GB (`SGLang`, DeepSeek MLA + RadixAttention)
- `configs/vllm_l4_qwen7b_awq.json` — 1x L4 24GB (`vLLM`, AWQ INT4 weights + FP8 KV cache)
- `configs/local_cpu_llamacpp.json` — Local CPU (`llama.cpp` server + `local_sse_reference_server` profile)

---

## Container Build

```bash
docker build -t inferlens-bench:local .
docker run --rm -p 8080:8080 inferlens-bench:local
```
