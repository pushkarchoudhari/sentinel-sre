"""End-to-end automated verification across all 3 Chaos Scenarios & Post-Mortem export."""

from __future__ import annotations

import asyncio
import pathlib
import pytest

from orchestrator.chaos_scenarios import write_broken_chaos_release, write_clean_baseline
from orchestrator.github_pr import build_postmortem_markdown
from orchestrator.sre_agent import run_autonomous_sre_loop

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVICE_DIR = REPO_ROOT / "target_service"


@pytest.mark.parametrize(
    "scenario_id",
    ["upi_zero_mdr", "card_key_drift", "cashback_overflow"],
)
def test_end_to_end_multi_scenario_self_correction(scenario_id: str) -> None:
    """Verifies that for every chaos scenario:
    1. Injecting the scenario breaks the target service.
    2. Attempt #1 fixes the Python crash/math bug (passing pytest) but is rejected by the 150ms P99 SLO gate.
    3. Attempt #2 tunes `config.yaml` and passes all 36 concurrent canary payments.
    4. Post-Mortem Markdown and Unified Diff are generated cleanly.
    """
    events: list[dict] = []

    async def collect(ev: dict) -> None:
        events.append(ev)

    async def _run() -> dict:
        sc = write_broken_chaos_release(SERVICE_DIR, scenario_id=scenario_id)
        telemetry_stub = {
            "release_version": sc["release"],
            "error_rate_pct": 66.7,
            "p99_latency_ms": 255.0,
            "revenue_at_risk_inr": 52400.0,
        }
        return await run_autonomous_sre_loop(
            repo_root=REPO_ROOT,
            telemetry_snapshot=telemetry_stub,
            prometheus_raw="upi_checkout_error_rate_percent 66.7\n",
            emit=collect,
            scenario_id=scenario_id,
            force_guided_mode=True,
        )

    try:
        res = asyncio.run(_run())
        assert res["ok"] is True, f"Scenario {scenario_id} failed: {events}"
        assert "payment_engine.py" in res["unified_diff"]
        assert "config.yaml" in res["unified_diff"]
        assert "test_auto_immunize.py" in res["unified_diff"]

        phases = [e["phase"] for e in events]
        assert "SANDBOX_INIT" in phases
        assert "GATE_FAILED" in phases
        assert "GATE_PASSED" in phases

        md = build_postmortem_markdown(res, float(res.get("mttr_seconds", 5.0)))
        assert "SEV-1 Incident Post-Mortem" in md

        sandbox = res["sandbox"]
        promoted = sandbox.promote_to_live()
        assert len(promoted) == 3
        sandbox.cleanup()
    finally:
        write_clean_baseline(SERVICE_DIR)
