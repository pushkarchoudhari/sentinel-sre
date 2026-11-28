"""SentinelSRE Control Plane (:8000).

Mounts & supervises `target_service` (`/target/...`), drives realistic UPI/Card background
traffic, supports 3 selectable chaos scenarios, streams live Gemini 4 SRE remediation events
over SSE, exports executive Post-Mortems, and opens real GitHub Pull Requests.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import json
import os
import pathlib
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel

import target_service.app as target_app_mod
import target_service.payment_engine as payment_engine_mod
from orchestrator.chaos_scenarios import (
    list_scenarios,
    write_broken_chaos_release,
    write_clean_baseline,
)
from orchestrator.github_pr import build_postmortem_markdown, create_github_pull_request
from orchestrator.sandbox_runner import CanarySandbox
from orchestrator.sre_agent import run_autonomous_sre_loop

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVICE_DIR = REPO_ROOT / "target_service"
FRONTEND_HTML = REPO_ROOT / "frontend" / "index.html"

load_dotenv(REPO_ROOT / ".env")


class ChaosInjectRequest(BaseModel):
    scenario_id: str = "upi_zero_mdr"


class RemediateRequest(BaseModel):
    api_key: str | None = None
    screenshot_b64: str | None = None
    screenshot_mime: str | None = None
    force_guided_mode: bool = False


class GitHubPRRequest(BaseModel):
    github_token: str | None = None
    github_repo: str | None = None


class TrafficToggleRequest(BaseModel):
    enabled: bool


STATE: dict[str, Any] = {
    "traffic_task": None,
    "traffic_enabled": True,
    "agent_running": False,
    "active_scenario": "upi_zero_mdr",
    "last_sandbox": None,
    "last_report": None,
    "last_patched_files": {},
    "post_deploy_verified": False,
}


async def _invoke_target_checkout(payload: dict[str, Any]) -> None:
    """Dispatches a real HTTP ASGI checkout call against `target_service.app`."""
    raw = json.dumps(payload).encode("utf-8")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/checkout",
        "raw_path": b"/api/checkout",
        "query_string": b"",
        "headers": [
            (b"host", b"target.local"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(raw)).encode("ascii")),
        ],
        "client": ("127.0.0.1", 51000),
        "server": ("target.local", 8000),
    }
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": raw, "more_body": False}
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(_: dict[str, Any]) -> None:
        return None

    with contextlib.suppress(Exception):
        await target_app_mod.app(scope, receive, send)


def _reload_live_target_service(reset_metrics: bool = True) -> None:
    """Hot-reloads `payment_engine` & updates `target_service.app` after deploy or promotion."""
    importlib.reload(payment_engine_mod)
    target_app_mod.calculate_settlement = payment_engine_mod.calculate_settlement
    if reset_metrics:
        target_app_mod.METRICS["requests_total"] = 0
        target_app_mod.METRICS["requests_success_total"] = 0
        target_app_mod.METRICS["requests_error_total"] = 0
        target_app_mod.METRICS["revenue_processed_inr"] = 0.0
        target_app_mod.METRICS["revenue_at_risk_inr"] = 0.0
        target_app_mod.METRICS["latencies_ms"].clear()
        target_app_mod.RECENT_LOGS.clear()


async def _send_target_burst(count: int = 10) -> None:
    await asyncio.gather(
        *(
            _invoke_target_checkout(
                {
                    "amount_inr": 1400.0 + (i * 220.0),
                    "rail": "UPI" if i % 3 != 0 else "CARD",
                    "promo_applied": True,
                    "merchant_id": f"MERCH_IN_{i:02d}",
                }
            )
            for i in range(count)
        ),
        return_exceptions=True,
    )


async def _background_traffic_loop() -> None:
    """Sends steady realistic UPI & Card checkout traffic to the live target service."""
    counter = 0
    while True:
        await asyncio.sleep(0.8)
        if not STATE.get("traffic_enabled", True):
            continue
        counter += 1
        rail = "UPI" if counter % 3 != 0 else "CARD"
        await _invoke_target_checkout(
            {
                "amount_inr": float(850 + ((counter * 175) % 4200)),
                "rail": rail,
                "promo_applied": True,
                "merchant_id": f"MERCH_IN_{counter % 8:02d}",
            }
        )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    write_clean_baseline(SERVICE_DIR)
    _reload_live_target_service(reset_metrics=True)
    await _send_target_burst(6)
    STATE["traffic_task"] = asyncio.create_task(_background_traffic_loop())
    try:
        yield
    finally:
        task = STATE.get("traffic_task")
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        last_sb: CanarySandbox | None = STATE.get("last_sandbox")
        if last_sb:
            last_sb.cleanup()


app = FastAPI(title="SentinelSRE Control Plane", version="1.2.0", lifespan=lifespan)
app.mount("/target", target_app_mod.app)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(FRONTEND_HTML)


@app.get("/api/status")
async def get_status() -> dict[str, Any]:
    telemetry = await target_app_mod.telemetry_summary()
    prom_raw = await target_app_mod.prometheus_metrics()

    env_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    has_env_key = bool(env_key and env_key != "your_google_ai_studio_api_key_here")

    return {
        "prod_reachable": True,
        "prod_url": "/target",
        "traffic_enabled": STATE["traffic_enabled"],
        "agent_running": STATE["agent_running"],
        "active_scenario": STATE["active_scenario"],
        "scenarios": list_scenarios(),
        "has_env_api_key": has_env_key,
        "post_deploy_verified": STATE["post_deploy_verified"],
        "models": {
            "rca": os.getenv("GEMINI_RCA_MODEL", "gemini-4-carbon"),
            "exec": os.getenv("GEMINI_EXEC_MODEL", "gemini-4-hydrogen"),
        },
        "telemetry": telemetry,
        "prometheus_raw": prom_raw,
        "last_report": STATE["last_report"],
    }


@app.post("/api/traffic")
async def toggle_traffic(req: TrafficToggleRequest) -> dict[str, Any]:
    STATE["traffic_enabled"] = req.enabled
    return {"traffic_enabled": STATE["traffic_enabled"]}


@app.post("/api/chaos/inject")
async def inject_chaos(req: ChaosInjectRequest | None = None) -> dict[str, Any]:
    """Deploys the chosen faulty chaos release and fires a live traffic burst."""
    if STATE["agent_running"]:
        raise HTTPException(status_code=409, detail="SRE Agent is currently running.")

    scenario_id = req.scenario_id if req else "upi_zero_mdr"
    STATE["active_scenario"] = scenario_id
    STATE["post_deploy_verified"] = False
    STATE["last_report"] = None
    STATE["last_patched_files"] = {}

    old_sb: CanarySandbox | None = STATE.get("last_sandbox")
    if old_sb:
        old_sb.cleanup()
        STATE["last_sandbox"] = None

    sc = write_broken_chaos_release(SERVICE_DIR, scenario_id=scenario_id)
    _reload_live_target_service(reset_metrics=True)
    STATE["traffic_enabled"] = True
    await _send_target_burst(12)

    return {"injected": True, "scenario_id": sc["id"], "release": sc["release"]}


@app.post("/api/demo/reset")
async def reset_demo() -> dict[str, Any]:
    """Restores clean `v2.4.0-stable` release for repeatable demos."""
    if STATE["agent_running"]:
        raise HTTPException(status_code=409, detail="Wait for SRE Agent run to complete.")

    old_sb: CanarySandbox | None = STATE.get("last_sandbox")
    if old_sb:
        old_sb.cleanup()
        STATE["last_sandbox"] = None
    STATE["last_report"] = None
    STATE["last_patched_files"] = {}
    STATE["post_deploy_verified"] = False

    write_clean_baseline(SERVICE_DIR)
    _reload_live_target_service(reset_metrics=True)
    await _send_target_burst(6)
    return {"reset": True, "release": "v2.4.0-stable"}


@app.post("/api/sre/remediate")
async def remediate_incident(req: RemediateRequest) -> StreamingResponse:
    """Streams real-time SSE events while Gemini 4 diagnoses & canary-verifies the fix."""
    if STATE["agent_running"]:
        raise HTTPException(status_code=409, detail="SRE Agent is already running.")

    telemetry_snapshot = await target_app_mod.telemetry_summary()
    prom_raw = await target_app_mod.prometheus_metrics()

    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def emit(event: dict[str, Any]) -> None:
        await queue.put(event)

    async def worker() -> None:
        STATE["agent_running"] = True
        STATE["post_deploy_verified"] = False
        old_sb: CanarySandbox | None = STATE.get("last_sandbox")
        if old_sb:
            old_sb.cleanup()
            STATE["last_sandbox"] = None

        try:
            result = await run_autonomous_sre_loop(
                repo_root=REPO_ROOT,
                telemetry_snapshot=telemetry_snapshot,
                prometheus_raw=prom_raw,
                emit=emit,
                scenario_id=STATE["active_scenario"],
                api_key_override=req.api_key,
                screenshot_b64=req.screenshot_b64,
                screenshot_mime=req.screenshot_mime,
                force_guided_mode=req.force_guided_mode,
            )
            sandbox_obj: CanarySandbox = result.pop("sandbox")
            STATE["last_sandbox"] = sandbox_obj
            STATE["last_patched_files"] = sandbox_obj.read_editable_files()
            STATE["last_report"] = result
            await queue.put({"phase": "COMPLETE", "report": result})
        except Exception as exc:
            await queue.put(
                {
                    "phase": "ERROR",
                    "title": "Autonomous Remediation Error",
                    "detail": f"{type(exc).__name__}: {exc}",
                }
            )
        finally:
            STATE["agent_running"] = False
            await queue.put(None)

    asyncio.create_task(worker())

    async def event_stream() -> AsyncGenerator[str, None]:
        while True:
            item = await queue.get()
            if item is None:
                break
            yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/api/sre/promote")
async def promote_verified_patch() -> dict[str, Any]:
    """Promotes the canary-verified sandbox patch into live `target_service/` & verifies post-deploy SLA."""
    sb: CanarySandbox | None = STATE.get("last_sandbox")
    report: dict[str, Any] | None = STATE.get("last_report")
    if not sb or not report or not report.get("ok"):
        raise HTTPException(status_code=400, detail="No verified canary patch ready to promote.")

    promoted_files = sb.promote_to_live()
    sb.cleanup()
    STATE["last_sandbox"] = None
    report["promoted"] = True
    report["promoted_files"] = promoted_files

    _reload_live_target_service(reset_metrics=True)
    await _send_target_burst(10)

    tel_after = await target_app_mod.telemetry_summary()
    post_ok = (tel_after.get("error_rate_pct", 100) <= 0.5) and (
        tel_after.get("p99_latency_ms", 999) <= 150.0
    )
    STATE["post_deploy_verified"] = post_ok

    return {
        "promoted": True,
        "promoted_files": promoted_files,
        "post_deploy_verified": post_ok,
        "post_deploy_p99_ms": tel_after.get("p99_latency_ms", 0),
    }


@app.get("/api/sre/postmortem", response_class=PlainTextResponse)
async def download_postmortem() -> PlainTextResponse:
    report: dict[str, Any] | None = STATE.get("last_report")
    if not report:
        raise HTTPException(status_code=400, detail="Run remediation first to generate a post-mortem.")
    md = build_postmortem_markdown(report, float(report.get("mttr_seconds", 5.5)))
    headers = {
        "Content-Disposition": f'attachment; filename="SentinelSRE_PostMortem_{report.get("sandbox_id", "report")}.md"'
    }
    return PlainTextResponse(content=md, headers=headers)


@app.post("/api/sre/github-pr")
async def open_github_pr(req: GitHubPRRequest) -> dict[str, Any]:
    report: dict[str, Any] | None = STATE.get("last_report")
    patched: dict[str, str] = STATE.get("last_patched_files") or {}
    if not report or not report.get("ok") or not patched:
        raise HTTPException(status_code=400, detail="Verify a sandbox patch before opening a GitHub PR.")

    token = (req.github_token or os.getenv("GITHUB_TOKEN") or "").strip()
    repo = (req.github_repo or os.getenv("GITHUB_REPO") or "").strip()
    if not token or not repo:
        raise HTTPException(
            status_code=400,
            detail="Provide both a GitHub Personal Access Token and owner/repo (e.g., pushkar/sentinel-sre).",
        )

    title = f"[SentinelSRE] Canary-Verified Fix: {(report.get('rca') or {}).get('incident_title', 'Outage Remediation')}"
    body = build_postmortem_markdown(report, float(report.get("mttr_seconds", 5.5)))
    files_for_pr = {
        k: v
        for k, v in patched.items()
        if k in {"payment_engine.py", "config.yaml", "tests/test_auto_immunize.py"}
    }
    try:
        return create_github_pull_request(
            token=token,
            repo=repo,
            patched_files=files_for_pr,
            title=title[:120],
            body=body,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"GitHub API error: {exc}") from exc
