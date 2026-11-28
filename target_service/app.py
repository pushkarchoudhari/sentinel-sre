"""UPI Payment Gateway Microservice with Prometheus metrics & structured JSON logs."""

from __future__ import annotations

import asyncio
import collections
import json
import math
import pathlib
import time
import traceback
import uuid
from datetime import datetime, timezone
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from target_service.payment_engine import calculate_settlement

SERVICE_DIR = pathlib.Path(__file__).resolve().parent
CONFIG_PATH = SERVICE_DIR / "config.yaml"

app = FastAPI(title="UPI Payment Gateway Service", version="2.4.0")


class CheckoutRequest(BaseModel):
    amount_inr: float = Field(default=1450.0, gt=0)
    rail: str = Field(default="UPI", description="UPI or CARD")
    promo_applied: bool = Field(default=True)
    merchant_id: str = Field(default="MERCH_ MUMBAI_01")


# In-memory Prometheus metrics & structured ring-buffer logs
METRICS: dict[str, Any] = {
    "requests_total": 0,
    "requests_success_total": 0,
    "requests_error_total": 0,
    "revenue_processed_inr": 0.0,
    "revenue_at_risk_inr": 0.0,
    "latencies_ms": collections.deque(maxlen=300),
}
RECENT_LOGS: collections.deque[dict[str, Any]] = collections.deque(maxlen=120)


_CONFIG_CACHE: dict[str, Any] = {"mtime": -1.0, "data": {}}


def load_config() -> dict[str, Any]:
    mtime = CONFIG_PATH.stat().st_mtime
    if _CONFIG_CACHE["mtime"] != mtime:
        with CONFIG_PATH.open("r", encoding="utf-8") as fh:
            _CONFIG_CACHE["data"] = yaml.safe_load(fh) or {}
        _CONFIG_CACHE["mtime"] = mtime
    return _CONFIG_CACHE["data"]


def emit_log(level: str, event: str, **fields: Any) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": "upi-payment-gateway",
        "level": level,
        "event": event,
        **fields,
    }
    RECENT_LOGS.append(entry)


def compute_percentile(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    cfg = load_config()
    latencies = list(METRICS["latencies_ms"])
    total = METRICS["requests_total"]
    errors = METRICS["requests_error_total"]
    error_rate = round((errors / total) * 100.0, 2) if total > 0 else 0.0
    p99_ms = compute_percentile(latencies, 99)
    slo = cfg.get("slo_targets", {})
    slo_ok = (
        error_rate <= float(slo.get("max_error_rate_pct", 0.5))
        and p99_ms <= float(slo.get("max_p99_latency_ms", 150.0))
    )
    return {
        "status": "ok" if slo_ok else "degraded",
        "release_version": cfg.get("release_version", "unknown"),
        "slo_healthy": slo_ok,
        "error_rate_pct": error_rate,
        "p99_latency_ms": p99_ms,
    }


@app.post("/api/checkout")
async def checkout(payload: CheckoutRequest, request: Request) -> dict[str, Any]:
    start = time.perf_counter()
    txn_id = f"TXN-{uuid.uuid4().hex[:8].upper()}"
    cfg = load_config()
    perf = cfg.get("performance", {})

    METRICS["requests_total"] += 1

    try:
        # Simulate ledger write latency governed by config.yaml
        delay_ms = float(perf.get("ledger_sync_delay_ms", 12.0))
        if not bool(perf.get("batch_settlement_enabled", True)):
            # Unbatched synchronous fsync adds contention penalty under load
            delay_ms += 45.0
        if delay_ms > 0:
            await asyncio.sleep(delay_ms / 1000.0)

        result = calculate_settlement(
            txn_id=txn_id,
            amount_inr=payload.amount_inr,
            rail=payload.rail,
            promo_applied=payload.promo_applied,
            config=cfg,
        )

        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        METRICS["latencies_ms"].append(elapsed_ms)
        METRICS["requests_success_total"] += 1
        METRICS["revenue_processed_inr"] = round(
            METRICS["revenue_processed_inr"] + payload.amount_inr, 2
        )

        slo_limit = float(cfg.get("slo_targets", {}).get("max_p99_latency_ms", 150.0))
        if elapsed_ms > slo_limit:
            emit_log(
                "WARN",
                "checkout_slo_latency_breach",
                txn_id=txn_id,
                rail=payload.rail,
                latency_ms=elapsed_ms,
                slo_limit_ms=slo_limit,
                ledger_sync_delay_ms=perf.get("ledger_sync_delay_ms"),
                batch_settlement_enabled=perf.get("batch_settlement_enabled"),
                release=result.release_version,
            )
        else:
            emit_log(
                "INFO",
                "checkout_succeeded",
                txn_id=txn_id,
                rail=payload.rail,
                amount_inr=payload.amount_inr,
                latency_ms=elapsed_ms,
                release=result.release_version,
            )

        return {
            "ok": True,
            "txn_id": result.txn_id,
            "rail": result.rail,
            "amount_inr": result.amount_inr,
            "fee_inr": result.fee_inr,
            "cashback_inr": result.cashback_inr,
            "net_settlement_inr": result.net_settlement_inr,
            "latency_ms": elapsed_ms,
            "release_version": result.release_version,
        }

    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        METRICS["latencies_ms"].append(elapsed_ms)
        METRICS["requests_error_total"] += 1
        METRICS["revenue_at_risk_inr"] = round(
            METRICS["revenue_at_risk_inr"] + payload.amount_inr, 2
        )
        tb_str = traceback.format_exc()
        emit_log(
            "ERROR",
            "checkout_exception",
            txn_id=txn_id,
            rail=payload.rail,
            amount_inr=payload.amount_inr,
            promo_applied=payload.promo_applied,
            error_type=type(exc).__name__,
            error_message=str(exc),
            traceback=tb_str,
            release=cfg.get("release_version", "unknown"),
        )
        raise HTTPException(
            status_code=500,
            detail={
                "txn_id": txn_id,
                "error": f"{type(exc).__name__}: {exc}",
                "release_version": cfg.get("release_version", "unknown"),
            },
        ) from exc


@app.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics() -> str:
    cfg = load_config()
    latencies = list(METRICS["latencies_ms"])
    total = METRICS["requests_total"]
    errors = METRICS["requests_error_total"]
    p50 = compute_percentile(latencies, 50)
    p95 = compute_percentile(latencies, 95)
    p99 = compute_percentile(latencies, 99)
    err_pct = round((errors / total) * 100.0, 2) if total > 0 else 0.0
    version = cfg.get("release_version", "unknown")

    lines = [
        "# HELP upi_checkout_requests_total Total payment checkout requests",
        "# TYPE upi_checkout_requests_total counter",
        f'upi_checkout_requests_total{{release="{version}"}} {total}',
        "# HELP upi_checkout_errors_total Total failed 5xx payment checkout requests",
        "# TYPE upi_checkout_errors_total counter",
        f'upi_checkout_errors_total{{release="{version}"}} {errors}',
        "# HELP upi_checkout_error_rate_percent Current 5xx error percentage",
        "# TYPE upi_checkout_error_rate_percent gauge",
        f"upi_checkout_error_rate_percent {err_pct}",
        "# HELP upi_checkout_latency_p50_ms 50th percentile latency in ms",
        "# TYPE upi_checkout_latency_p50_ms gauge",
        f"upi_checkout_latency_p50_ms {p50}",
        "# HELP upi_checkout_latency_p95_ms 95th percentile latency in ms",
        "# TYPE upi_checkout_latency_p95_ms gauge",
        f"upi_checkout_latency_p95_ms {p95}",
        "# HELP upi_checkout_latency_p99_ms 99th percentile latency in ms",
        "# TYPE upi_checkout_latency_p99_ms gauge",
        f"upi_checkout_latency_p99_ms {p99}",
        "# HELP upi_revenue_at_risk_inr Cumulative failed checkout volume in INR",
        "# TYPE upi_revenue_at_risk_inr gauge",
        f"upi_revenue_at_risk_inr {METRICS['revenue_at_risk_inr']}",
        "# HELP upi_revenue_processed_inr Cumulative successful checkout volume in INR",
        "# TYPE upi_revenue_processed_inr gauge",
        f"upi_revenue_processed_inr {METRICS['revenue_processed_inr']}",
    ]
    return "\n".join(lines) + "\n"


@app.get("/telemetry/summary")
async def telemetry_summary() -> dict[str, Any]:
    cfg = load_config()
    latencies = list(METRICS["latencies_ms"])
    total = METRICS["requests_total"]
    errors = METRICS["requests_error_total"]
    p50 = compute_percentile(latencies, 50)
    p95 = compute_percentile(latencies, 95)
    p99 = compute_percentile(latencies, 99)
    err_pct = round((errors / total) * 100.0, 2) if total > 0 else 0.0
    slo = cfg.get("slo_targets", {})
    max_err = float(slo.get("max_error_rate_pct", 0.5))
    max_p99 = float(slo.get("max_p99_latency_ms", 150.0))

    alerts: list[dict[str, str]] = []
    if total >= 5 and err_pct > max_err:
        alerts.append(
            {
                "severity": "CRITICAL",
                "name": "HighPaymentErrorRate",
                "summary": f"5xx Error Rate is {err_pct}% (SLO threshold <= {max_err}%)",
            }
        )
    if total >= 5 and p99 > max_p99:
        alerts.append(
            {
                "severity": "CRITICAL",
                "name": "PaymentLatencySLOBreach",
                "summary": f"P99 Latency is {p99}ms (SLO threshold <= {max_p99}ms)",
            }
        )

    return {
        "release_version": cfg.get("release_version", "unknown"),
        "requests_total": total,
        "requests_success_total": METRICS["requests_success_total"],
        "requests_error_total": errors,
        "error_rate_pct": err_pct,
        "p50_latency_ms": p50,
        "p95_latency_ms": p95,
        "p99_latency_ms": p99,
        "revenue_processed_inr": METRICS["revenue_processed_inr"],
        "revenue_at_risk_inr": METRICS["revenue_at_risk_inr"],
        "slo_targets": {"max_error_rate_pct": max_err, "max_p99_latency_ms": max_p99},
        "alerts": alerts,
        "recent_logs": list(RECENT_LOGS)[-25:],
    }


@app.post("/telemetry/reset")
async def reset_telemetry() -> dict[str, bool]:
    METRICS["requests_total"] = 0
    METRICS["requests_success_total"] = 0
    METRICS["requests_error_total"] = 0
    METRICS["revenue_processed_inr"] = 0.0
    METRICS["revenue_at_risk_inr"] = 0.0
    METRICS["latencies_ms"].clear()
    RECENT_LOGS.clear()
    return {"reset": True}
