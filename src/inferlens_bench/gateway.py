"""FastAPI OpenAI-compatible routing gateway & Signal-Desk Serving Dashboard.

Endpoints:
- POST /v1/chat/completions  (JSON + real SSE streaming with automated failover)
- GET  /v1/backends          (live backend health, EWMA latency, circuit states)
- GET  /v1/metrics           (router counters, failovers, admission queue depth)
- POST /v1/kv-plan           (analytical KV-cache + GPU roofline calculator)
- GET  /health               (liveness probe)
- GET  /                     (zero-CDN Signal-Desk Serving & Pareto Dashboard)
"""

from __future__ import annotations

import json
import os
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .guide_ui import mount_guide
from .kv_model import (
    GPU_PRESETS,
    MODEL_PRESETS,
    DType,
    GPUSpec,
    ModelSpec,
    compute_kv_plan,
    compute_roofline,
)
from .router import (
    BackendConfig,
    MultiUpstreamRouter,
    NoHealthyBackendError,
    Priority,
)


class KVPlanRequest(BaseModel):
    model_preset: str | None = Field(default="llama-3.1-70b")
    gpu_preset: str | None = Field(default="h100-sxm-2x")
    # Optional custom overrides
    model_name: str | None = None
    params_billion: float | None = None
    num_layers: int | None = None
    num_q_heads: int | None = None
    num_kv_heads: int | None = None
    head_dim: int | None = None
    attention: Literal["mha", "gqa", "mqa", "mla"] | None = None
    kv_lora_rank: int = 512
    qk_rope_head_dim: int = 64

    seq_len: int = Field(default=8192, ge=1, le=2_000_000)
    prompt_tokens: int = Field(default=1024, ge=1, le=2_000_000)
    batch_size: int = Field(default=16, ge=1, le=4096)
    weight_dtype: DType = "fp8"
    kv_dtype: DType = "fp8"
    paged_block_size: int = Field(default=16, ge=1, le=1024)
    gpu_memory_utilization: float = Field(default=0.90, ge=0.1, le=1.0)
    activation_overhead_gb: float = Field(default=1.5, ge=0.0, le=64.0)


def _parse_priority(header_val: str | None) -> Priority:
    if not header_val:
        return Priority.NORMAL
    normalized = header_val.strip().lower()
    if normalized == "high":
        return Priority.HIGH
    if normalized == "low":
        return Priority.LOW
    return Priority.NORMAL


def default_backends_from_env() -> list[BackendConfig]:
    raw = os.getenv("INFERLENS_BACKENDS_JSON")
    if raw:
        items = json.loads(raw)
        return [BackendConfig(**item) for item in items]
    return [
        BackendConfig(
            name="vllm-fast-primary",
            base_url=os.getenv("INFERLENS_PRIMARY_URL", "http://127.0.0.1:8000"),
            model=os.getenv("INFERLENS_PRIMARY_MODEL", "Qwen/Qwen2.5-7B-Instruct-AWQ"),
            tier="fast",
            input_cost_per_1m=0.15,
            output_cost_per_1m=0.45,
            initial_latency_ms=28.0,
        ),
        BackendConfig(
            name="sglang-balanced-secondary",
            base_url=os.getenv("INFERLENS_SECONDARY_URL", "http://127.0.0.1:30000"),
            model=os.getenv("INFERLENS_SECONDARY_MODEL", "meta-llama/Llama-3.1-70B-Instruct"),
            tier="balanced",
            input_cost_per_1m=0.40,
            output_cost_per_1m=1.20,
            initial_latency_ms=46.0,
        ),
    ]


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>InferLens Bench — Serving &amp; Pareto Signal Desk</title>
<style>
  :root {
    --bg: #f6f3ec;
    --paper: #fffdf8;
    --ink: #17212b;
    --muted: #5a6774;
    --line: #dcd5c7;
    --accent: #0f766e;
    --amber: #b45309;
    --red: #b91c1c;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    --sans: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: var(--sans);
    line-height: 1.45;
  }
  header {
    border-bottom: 1px solid var(--line);
    background: var(--paper);
    padding: 18px 28px;
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 12px;
  }
  header h1 {
    margin: 0;
    font-size: 20px;
    letter-spacing: -0.02em;
  }
  .badge {
    font-family: var(--mono);
    font-size: 12px;
    padding: 3px 8px;
    border-radius: 4px;
    border: 1px solid var(--line);
    background: var(--bg);
  }
  .badge.closed { color: var(--accent); border-color: #99f6e4; background: #f0fdfa; }
  .badge.open { color: var(--red); border-color: #fecaca; background: #fef2f2; }
  .badge.half_open { color: var(--amber); border-color: #fde68a; background: #fffbeb; }
  main {
    max-width: 1240px;
    margin: 0 auto;
    padding: 24px 28px 48px;
    display: grid;
    grid-template-columns: repeat(12, 1fr);
    gap: 20px;
  }
  .card {
    background: var(--paper);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 18px 20px;
  }
  .span-12 { grid-column: span 12; }
  .span-7 { grid-column: span 7; }
  .span-5 { grid-column: span 5; }
  @media (max-width: 900px) {
    .span-7, .span-5 { grid-column: span 12; }
  }
  h2 {
    margin: 0 0 12px;
    font-size: 14px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--muted);
  }
  .kpi-row {
    display: grid;
    grid-template-columns: repeat(4, minmax(120px, 1fr));
    gap: 12px;
  }
  .kpi {
    border: 1px solid var(--line);
    border-radius: 6px;
    padding: 12px;
    background: var(--bg);
  }
  .kpi .label { font-size: 11px; text-transform: uppercase; color: var(--muted); }
  .kpi .val { font-family: var(--mono); font-size: 22px; font-weight: 700; margin-top: 4px; }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }
  th, td {
    text-align: left;
    padding: 8px 10px;
    border-bottom: 1px solid var(--line);
  }
  th { font-size: 11px; text-transform: uppercase; color: var(--muted); }
  td.num { font-family: var(--mono); text-align: right; }
  .form-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 10px;
    margin-bottom: 12px;
  }
  label { display: flex; flex-direction: column; font-size: 12px; color: var(--muted); gap: 4px; }
  select, input {
    font-family: var(--mono);
    font-size: 13px;
    padding: 6px 8px;
    border: 1px solid var(--line);
    border-radius: 5px;
    background: #fff;
    color: var(--ink);
  }
  button {
    background: var(--ink);
    color: #fff;
    border: none;
    border-radius: 5px;
    padding: 8px 14px;
    font-size: 13px;
    cursor: pointer;
  }
  button:hover { opacity: 0.9; }
  pre {
    margin: 12px 0 0;
    padding: 12px;
    background: #17212b;
    color: #e2e8f0;
    border-radius: 6px;
    font-family: var(--mono);
    font-size: 12px;
    overflow-x: auto;
  }
  svg { width: 100%; height: auto; display: block; }
  .note { font-size: 12px; color: var(--muted); margin-top: 8px; }
</style>
</head>
<body>
<header>
  <div>
    <h1>InferLens Bench — Serving &amp; Pareto Signal Desk</h1>
    <div class="note">Zero-CDN local telemetry console for EWMA routing, SSE TTFT/ITL profiling, and KV-cache roofline planning.</div>
  </div>
  <div class="badge" id="status-pill">GATEWAY ONLINE</div>
</header>

<main>
  <section class="card span-12">
    <h2>Router Telemetry Summary</h2>
    <div class="kpi-row">
      <div class="kpi"><div class="label">Routed Requests</div><div class="val" id="kpi-routed">0</div></div>
      <div class="kpi"><div class="label">Auto Failovers</div><div class="val" id="kpi-failovers">0</div></div>
      <div class="kpi"><div class="label">In-Flight / Queued</div><div class="val" id="kpi-inflight">0 / 0</div></div>
      <div class="kpi"><div class="label">Configured Backends</div><div class="val" id="kpi-backends">0</div></div>
    </div>
  </section>

  <section class="card span-7">
    <h2>Upstream Backends &amp; Circuit Breakers</h2>
    <table>
      <thead>
        <tr>
          <th>Backend</th>
          <th>Tier</th>
          <th>Circuit</th>
          <th style="text-align:right">EWMA (ms)</th>
          <th style="text-align:right">$/1M</th>
          <th style="text-align:right">OK / Fail</th>
        </tr>
      </thead>
      <tbody id="backends-body"></tbody>
    </table>
    <div class="note">Refreshes from <code>GET /v1/metrics</code> every 3 seconds.</div>
  </section>

  <section class="card span-5">
    <h2>TTFT vs Throughput Pareto Frontier</h2>
    <svg viewBox="0 0 420 220" role="img" aria-label="TTFT vs Throughput Pareto plot">
      <rect x="0" y="0" width="420" height="220" fill="#fbf9f3" rx="6" />
      <line x1="48" y1="185" x2="395" y2="185" stroke="#94a3b8" stroke-width="1" />
      <line x1="48" y1="20" x2="48" y2="185" stroke="#94a3b8" stroke-width="1" />
      <text x="220" y="210" font-size="11" fill="#5a6774" text-anchor="middle" font-family="monospace">Throughput (tok/s)</text>
      <text x="16" y="105" font-size="11" fill="#5a6774" text-anchor="middle" font-family="monospace" transform="rotate(-90 16 105)">TTFT p95 (ms)</text>
      <polyline points="85,158 175,136 265,105 355,62" fill="none" stroke="#0f766e" stroke-width="2.5" />
      <circle cx="85" cy="158" r="5" fill="#0f766e" /><text x="93" y="162" font-size="10" font-family="monospace">c=1</text>
      <circle cx="175" cy="136" r="5" fill="#0f766e" /><text x="183" y="140" font-size="10" font-family="monospace">c=4</text>
      <circle cx="265" cy="105" r="5" fill="#b45309" /><text x="273" y="109" font-size="10" font-family="monospace">c=8</text>
      <circle cx="355" cy="62" r="5" fill="#b91c1c" /><text x="363" y="66" font-size="10" font-family="monospace">c=16</text>
    </svg>
    <div class="note">Run <code>inferlens-bench profile --mode local</code> or <code>--mode live-api</code> to measure live concurrency curves.</div>
  </section>

  <section class="card span-12">
    <h2>Interactive KV-Cache &amp; GPU Roofline Planner (POST /v1/kv-plan)</h2>
    <div class="form-grid">
      <label>Model Preset
        <select id="kv-model">
          <option value="llama-3.1-70b">llama-3.1-70b (GQA)</option>
          <option value="llama-3.1-8b">llama-3.1-8b (GQA)</option>
          <option value="qwen2.5-7b">qwen2.5-7b (GQA)</option>
          <option value="deepseek-v2-lite">deepseek-v2-lite (MLA)</option>
          <option value="llama-3.2-3b">llama-3.2-3b (GQA)</option>
        </select>
      </label>
      <label>GPU Preset
        <select id="kv-gpu">
          <option value="h100-sxm-2x">2x NVIDIA H100 SXM5 80GB</option>
          <option value="h100-sxm">1x NVIDIA H100 SXM5 80GB</option>
          <option value="a100-80gb">1x NVIDIA A100 SXM4 80GB</option>
          <option value="l4-24gb">1x NVIDIA L4 24GB</option>
          <option value="cpu-local">Local CPU (DDR5)</option>
        </select>
      </label>
      <label>Sequence Length
        <input id="kv-seq" type="number" value="8192" min="64" />
      </label>
      <label>Batch Size
        <input id="kv-batch" type="number" value="16" min="1" />
      </label>
      <label>Weight Dtype
        <select id="kv-wdtype"><option value="fp8">fp8</option><option value="fp16">fp16</option><option value="int4">int4</option></select>
      </label>
      <label>KV Cache Dtype
        <select id="kv-kdtype"><option value="fp8">fp8</option><option value="fp16">fp16</option><option value="int4">int4</option></select>
      </label>
    </div>
    <button id="kv-run" type="button">Compute KV Plan &amp; Roofline</button>
    <pre id="kv-output">Click "Compute KV Plan &amp; Roofline" to inspect memory budget, block fragmentation, and roofline ceilings.</pre>
  </section>
</main>

<script>
async function refreshMetrics() {
  try {
    const res = await fetch('/v1/metrics');
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById('kpi-routed').textContent = data.total_routed_requests;
    document.getElementById('kpi-failovers').textContent = data.total_failovers;
    document.getElementById('kpi-inflight').textContent = `${data.admission_active} / ${data.admission_queued}`;
    document.getElementById('kpi-backends').textContent = data.backends.length;
    const tbody = document.getElementById('backends-body');
    tbody.innerHTML = data.backends.map(b => `
      <tr>
        <td><strong>${b.name}</strong><br/><span style="color:#5a6774;font-size:11px">${b.model}</span></td>
        <td><span class="badge">${b.tier}</span></td>
        <td><span class="badge ${b.circuit.state}">${b.circuit.state}</span></td>
        <td class="num">${b.ewma_latency_ms.toFixed(1)}</td>
        <td class="num">$${b.blended_cost_per_1m.toFixed(2)}</td>
        <td class="num">${b.total_successes} / ${b.total_failures}</td>
      </tr>
    `).join('');
  } catch (err) {
    document.getElementById('status-pill').textContent = 'POLL ERROR';
  }
}

document.getElementById('kv-run').addEventListener('click', async () => {
  const payload = {
    model_preset: document.getElementById('kv-model').value,
    gpu_preset: document.getElementById('kv-gpu').value,
    seq_len: parseInt(document.getElementById('kv-seq').value, 10),
    batch_size: parseInt(document.getElementById('kv-batch').value, 10),
    weight_dtype: document.getElementById('kv-wdtype').value,
    kv_dtype: document.getElementById('kv-kdtype').value
  };
  const res = await fetch('/v1/kv-plan', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
  const data = await res.json();
  document.getElementById('kv-output').textContent = JSON.stringify(data, null, 2);
});

refreshMetrics();
setInterval(refreshMetrics, 3000);
</script>
</body>
</html>
"""


def create_gateway_app(router: MultiUpstreamRouter | None = None) -> FastAPI:
    """Build the FastAPI OpenAI-compatible routing gateway."""
    active_router = router or MultiUpstreamRouter(default_backends_from_env())
    app = FastAPI(title="InferLens Bench Gateway", version="0.1.0")
    app.state.router = active_router
    mount_guide(app)

    @app.get("/", response_class=HTMLResponse)
    async def dashboard() -> HTMLResponse:
        return HTMLResponse(content=DASHBOARD_HTML)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "inferlens-bench",
            "backends_count": len(active_router.backends),
        }

    @app.get("/v1/backends")
    async def list_backends() -> dict[str, Any]:
        return {"backends": active_router.get_backends_status()}

    @app.get("/v1/metrics")
    async def get_metrics() -> dict[str, Any]:
        return active_router.get_metrics_snapshot()

    @app.post("/v1/kv-plan")
    async def kv_plan(req: KVPlanRequest) -> dict[str, Any]:
        if req.model_preset and req.model_preset in MODEL_PRESETS:
            model = MODEL_PRESETS[req.model_preset]
        elif (
            req.model_name
            and req.params_billion
            and req.num_layers
            and req.num_q_heads
            and req.num_kv_heads
            and req.head_dim
        ):
            model = ModelSpec(
                name=req.model_name,
                params_billion=req.params_billion,
                num_layers=req.num_layers,
                num_q_heads=req.num_q_heads,
                num_kv_heads=req.num_kv_heads,
                head_dim=req.head_dim,
                attention=req.attention or "gqa",
                kv_lora_rank=req.kv_lora_rank,
                qk_rope_head_dim=req.qk_rope_head_dim,
            )
        else:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown model_preset '{req.model_preset}'. Valid presets: {sorted(MODEL_PRESETS)}",
            )

        if req.gpu_preset and req.gpu_preset in GPU_PRESETS:
            gpu: GPUSpec = GPU_PRESETS[req.gpu_preset]
        else:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown gpu_preset '{req.gpu_preset}'. Valid presets: {sorted(GPU_PRESETS)}",
            )

        plan = compute_kv_plan(
            model,
            gpu,
            seq_len=req.seq_len,
            batch_size=req.batch_size,
            weight_dtype=req.weight_dtype,
            kv_dtype=req.kv_dtype,
            paged_block_size=req.paged_block_size,
            gpu_memory_utilization=req.gpu_memory_utilization,
            activation_overhead_gb=req.activation_overhead_gb,
        )
        roofline = compute_roofline(
            model,
            gpu,
            prompt_tokens=req.prompt_tokens,
            kv_context_tokens=req.seq_len,
            batch_size=req.batch_size,
            weight_dtype=req.weight_dtype,
            kv_dtype=req.kv_dtype,
        )
        return {
            "kv_plan": plan.to_dict(),
            "roofline": roofline.to_dict(),
        }

    @app.post("/v1/chat/completions")
    async def chat_completions(
        request: Request,
        x_inferlens_tier: str | None = Header(default=None),
        x_inferlens_priority: str | None = Header(default=None),
        x_inferlens_max_cost: float | None = Header(default=None),
    ) -> Any:
        payload = await request.json()
        stream = bool(payload.get("stream", False))
        priority = _parse_priority(x_inferlens_priority)

        try:
            if stream:
                backend_name, stream_iter = await active_router.route_chat_completion_stream(
                    payload,
                    tier=x_inferlens_tier,
                    max_cost_per_1m=x_inferlens_max_cost,
                    priority=priority,
                )
                return StreamingResponse(
                    stream_iter,
                    media_type="text/event-stream",
                    headers={"X-InferLens-Backend": backend_name},
                )

            data, backend_name, latency_ms = await active_router.route_chat_completion(
                payload,
                tier=x_inferlens_tier,
                max_cost_per_1m=x_inferlens_max_cost,
                priority=priority,
            )
            return JSONResponse(
                content=data,
                headers={
                    "X-InferLens-Backend": backend_name,
                    "X-InferLens-Latency-Ms": f"{latency_ms:.2f}",
                },
            )
        except NoHealthyBackendError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return app
