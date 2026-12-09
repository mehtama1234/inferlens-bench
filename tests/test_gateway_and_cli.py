"""FastAPI TestClient and CLI tests for gateway endpoints and commands."""

from __future__ import annotations

import json

import httpx
from fastapi.testclient import TestClient

from inferlens_bench.cli import main as cli_main
from inferlens_bench.gateway import create_gateway_app
from inferlens_bench.router import BackendConfig, MultiUpstreamRouter


def _build_mock_gateway() -> tuple[TestClient, MultiUpstreamRouter]:
    def handler(request: httpx.Request) -> httpx.Response:
        if "bad-primary" in str(request.url):
            return httpx.Response(503, json={"error": "upstream down"})
        body = json.loads(request.content.decode("utf-8"))
        if body.get("stream"):
            sse = (
                f"data: {json.dumps({'choices': [{'delta': {'content': 'streamed '}}]})}\n\n"
                f"data: {json.dumps({'choices': [{'delta': {'content': 'ok'}}]})}\n\n"
                "data: [DONE]\n\n"
            ).encode()
            return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "pong"}}],
                "usage": {"prompt_tokens": 6, "completion_tokens": 2, "total_tokens": 8},
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    router = MultiUpstreamRouter(
        [
            BackendConfig(
                name="bad-primary",
                base_url="http://bad-primary.local",
                model="m1",
                tier="fast",
                initial_latency_ms=10.0,
            ),
            BackendConfig(
                name="good-secondary",
                base_url="http://good-secondary.local",
                model="m2",
                tier="balanced",
                initial_latency_ms=25.0,
            ),
        ],
        http_client=client,
    )
    app = create_gateway_app(router=router)
    return TestClient(app), router


def test_gateway_health_backends_metrics_and_dashboard() -> None:
    tc, _ = _build_mock_gateway()

    r_health = tc.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"
    assert r_health.json()["backends_count"] == 2

    r_dash = tc.get("/")
    assert r_dash.status_code == 200
    html = r_dash.text
    assert "InferLens Bench" in html
    # Zero-CDN guarantee: no external script/style URLs
    assert "https://" not in html
    assert "cdn." not in html.lower()

    r_backends = tc.get("/v1/backends")
    assert r_backends.status_code == 200
    assert len(r_backends.json()["backends"]) == 2

    r_metrics = tc.get("/v1/metrics")
    assert r_metrics.status_code == 200
    assert "total_routed_requests" in r_metrics.json()


def test_gateway_kv_plan_endpoint() -> None:
    tc, _ = _build_mock_gateway()

    resp = tc.post(
        "/v1/kv-plan",
        json={
            "model_preset": "deepseek-v2-lite",
            "gpu_preset": "a100-80gb",
            "seq_len": 4096,
            "batch_size": 8,
            "weight_dtype": "fp16",
            "kv_dtype": "fp16",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["kv_plan"]["attention"] == "mla"
    assert data["kv_plan"]["fits_in_vram"] is True
    assert data["roofline"]["ridge_point_flops_per_byte"] > 0

    bad = tc.post("/v1/kv-plan", json={"model_preset": "nonexistent-model"})
    assert bad.status_code == 422


def test_gateway_chat_completions_json_and_sse_failover() -> None:
    tc, _ = _build_mock_gateway()

    # Non-streaming JSON with automated failover from bad-primary -> good-secondary
    r_json = tc.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "ping"}], "stream": False},
        headers={"X-InferLens-Priority": "high"},
    )
    assert r_json.status_code == 200
    assert r_json.headers["X-InferLens-Backend"] == "good-secondary"
    assert r_json.json()["choices"][0]["message"]["content"] == "pong"

    # Real SSE streaming with automated failover
    r_sse = tc.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "stream"}], "stream": True},
    )
    assert r_sse.status_code == 200
    assert r_sse.headers["X-InferLens-Backend"] == "good-secondary"
    assert "streamed " in r_sse.text
    assert "[DONE]" in r_sse.text


def test_gateway_returns_503_when_all_backends_down() -> None:
    def always_503(_: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "down"})

    router = MultiUpstreamRouter(
        [BackendConfig(name="only", base_url="http://only.local", model="m")],
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(always_503)),
    )
    tc = TestClient(create_gateway_app(router=router))
    resp = tc.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hi"}], "stream": False},
    )
    assert resp.status_code == 503


def test_cli_kv_plan_json_output(capsys: object) -> None:
    rc = cli_main(["kv-plan", "--model", "llama-3.1-70b", "--gpu", "h100-sxm-2x", "--json"])
    assert rc == 0
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    parsed = json.loads(captured.out)
    assert parsed["kv_plan"]["fits_in_vram"] is True
    assert parsed["roofline"]["peak_tflops"] > 0
