"""Drawing Set (Guide) pages served under /guide/ by the same gateway app.

Pages are static HTML that fetch the gateway's real endpoints. The evidence API reads
the repository's own files at request time and reports exact file:line citations; when
the source tree is not present (e.g. an installed wheel) it answers 404 and the page
shows a "not wired" ghost instead of inventing anything.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

GUIDE_DIR = Path(__file__).resolve().parent / "guide"
REPO_ROOT = Path(__file__).resolve().parents[2]
PAGES = {"": "index.html", "kv": "kv.html", "evidence": "evidence.html"}


def _find(rel: str, needle: str, exact: bool = False) -> dict[str, Any] | None:
    path = REPO_ROOT / rel
    if not path.is_file():
        return None
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if (line.strip() == needle) if exact else (needle in line):
            text = line.strip()
            at = text.find(needle)
            if len(text) > 240:
                lo = max(0, at - 100)
                text = ("…" if lo else "") + text[lo : lo + 240] + "…"
            return {"file": rel, "line": i, "text": text}
    return None


def build_evidence(app: FastAPI) -> list[dict[str, Any]]:
    router = app.state.router
    tiers = sorted({rt.config.tier for rt in router.backends.values()})
    results = sorted(
        str(p.relative_to(REPO_ROOT))
        for p in REPO_ROOT.glob("bench_results/**/*.json")
    )
    catches = [
        {
            "id": "sweep-provenance",
            "title": "Benchmark table has no recorded run in the repo",
            "claim": [
                _find("README.md", "## Measured Benchmark Results"),
                _find("README.md", "Command executed on this machine"),
            ],
            "code": [_find("src/inferlens_bench/cli.py", '"--json-out"')],
            "fact": (
                f"{len(results)} result file(s) under bench_results/; the profiler writes JSON "
                "only when --json-out is given, so the README rows cannot be re-derived here."
            ),
            "live": {"result_files": results},
        },
        {
            "id": "quality-tier",
            "title": "The 'quality' tier is advertised but not configured",
            "claim": [_find("README.md", "- `X-InferLens-Tier: fast | balanced | quality`", exact=True)],
            "code": [
                _find("src/inferlens_bench/gateway.py", 'tier="fast"'),
                _find("src/inferlens_bench/gateway.py", 'tier="balanced"'),
                _find("src/inferlens_bench/router.py", "Fallback: if tier filter yielded"),
            ],
            "fact": (
                "Live router tiers: " + (", ".join(tiers) or "none")
                + ". A request for a missing tier silently falls back to every backend."
            ),
            "live": {"tiers": tiers},
        },
        {
            "id": "stream-failover",
            "title": "Streaming failover stops at the first byte",
            "claim": [_find("README.md", "both JSON and SSE streaming")],
            "code": [
                _find("src/inferlens_bench/router.py", "failover before first byte"),
                _find("src/inferlens_bench/router.py", "runtime.breaker.record_failure()"),
            ],
            "fact": (
                "Once an upstream stream has started, a mid-stream error is recorded and "
                "re-raised to the client; no other backend is tried."
            ),
            "live": {},
        },
    ]
    for c in catches:
        c["claim"] = [x for x in c["claim"] if x]
        c["code"] = [x for x in c["code"] if x]
    if "quality" in tiers:
        catches = [c for c in catches if c["id"] != "quality-tier"]
    return [c for c in catches if c["claim"] and c["code"]]


def mount_guide(app: FastAPI) -> None:
    app.mount("/guide/static", StaticFiles(directory=GUIDE_DIR / "static"), name="guide-static")

    @app.get("/guide", include_in_schema=False)
    async def guide_root() -> RedirectResponse:
        return RedirectResponse("/guide/", status_code=307)

    @app.get("/guide/api/evidence", include_in_schema=False)
    async def guide_evidence() -> dict[str, Any]:
        if not (REPO_ROOT / "README.md").is_file():
            raise HTTPException(status_code=404, detail="source tree not present")
        return {"catches": build_evidence(app)}

    @app.get("/guide/{page}", include_in_schema=False)
    @app.get("/guide/", include_in_schema=False)
    async def guide_page(page: str = "") -> FileResponse:
        name = PAGES.get(page)
        if name is None:
            raise HTTPException(status_code=404, detail="no such page")
        return FileResponse(GUIDE_DIR / name, media_type="text/html")
