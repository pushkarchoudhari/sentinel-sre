# SentinelSRE — Version-by-Version Build Log (`v1` -> `v4`)

This document tracks the exact evolution of **SentinelSRE**, starting from **`v1` (the initial core foundation)** and showing **what new capabilities, files, and upgrades were added in each version (`v2`, `v3`, `v4`)**.

Use this file to understand how the system grew layer by layer—and to explain your engineering progression clearly to hackathon judges or technical interviewers.

---

## Quick Version Overview

| Version | Milestone Name | What Was Built / Added |
| :--- | :--- | :--- |
| **`v1`** | **Core Service & Isolated Canary Foundation** | Live UPI/Card payment microservice, Prometheus `/metrics`, JSON logs, 2-defect outage baseline, and isolated `.sandbox_runs/` canary verifier (`pytest` + 36-req load gate). |
| **`v2`** | **Two-Tier Gemini 4 Agent & Live SSE Dashboard** | Wired `gemini-4-carbon` (RCA) + `gemini-4-hydrogen` (iterative tool-calling self-correction), FastAPI SSE control plane, unified `git diff`, and offline Guided Mode fallback. |
| **`v3`** | **Multi-Scenario Chaos, Multimodal RCA & GitOps Deliverables** | Added 3 selectable chaos outage bugs, multimodal alert screenshot upload, auto-immunize regression test generation, 1-click SEV-1 Post-Mortem `.md` export, and real GitHub PR creation (`github_pr.py`). |
| **`v4`** | **Interactive SRE Studio UI & Post-Deploy Watch** | Added 5-Stage Live Sandbox Visualizer, real-time P99 Latency Sparkline, Crisp Light / Midnight Aurora theme toggle, MTTR stopwatch badge, plain-English story drawer, and 10-payment Post-Deploy Canary Watch. |

---

## `v1` — Core Foundation (What We Built First)

**Goal of `v1`:** Build a 100% real, zero-Docker microservice that breaks deterministically and an isolated sandbox engine capable of proving whether a candidate fix is actually safe and fast.

### What Was Built in `v1`
1. **Target UPI & Card Payment Gateway (`target_service/`):**
   - [`target_service/payment_engine.py`](target_service/payment_engine.py): Core settlement, MDR fee (`0%` for UPI Zero-MDR vs `0.30%` for Cards), and promotional cashback calculator.
   - [`target_service/config.yaml`](target_service/config.yaml): Runtime fee rules, async batch settlement flags, WAL ledger sync delay (`12ms`), and strict SLO thresholds (`max_error_rate_pct: 0.5`, `max_p99_latency_ms: 150.0`).
   - [`target_service/app.py`](target_service/app.py): FastAPI service exposing `/api/checkout`, `/healthz`, raw Prometheus `/metrics`, and ring-buffer structured JSON logs (`/telemetry/summary`).
   - [`target_service/tests/test_payment_service.py`](target_service/tests/test_payment_service.py): Baseline `pytest` unit and Zero-MDR regression tests.
2. **Initial Two-Part Chaos Outage (`v2.4.1-bad`):**
   - Paired a **visible code crash** (`ZeroDivisionError` when UPI `fee_inr == 0.0`) with a **hidden config latency bug** (`ledger_sync_delay_ms: 210` + `batch_settlement_enabled: false`) so naive one-shot fixes would still breach latency SLAs.
3. **Isolated Ephemeral Canary Sandbox (`orchestrator/sandbox_runner.py`):**
   - Cloned `target_service/` into `.sandbox_runs/canary_<id>/` so live files are never touched during testing.
   - Added AST (`compile()`) and YAML validation + anti-cheat SLO guardrails.
   - Built a 2-gate verification pipeline in isolated child Python processes:
     - **Gate 1:** `pytest` unit test suite.
     - **Gate 2:** Concurrent 36-payment async ASGI load test measuring real `error_rate_pct`, `P50`, `P95`, and `P99` latency against the `150ms` SLO.

---

## `v2` — Two-Tier Gemini 4 Brain & Real-Time Control Plane (What We Added Second)

**Goal of `v2`:** Connect Gemini 4's reasoning and tool-calling loop to the `v1` sandbox and stream every hypothesis, failure, and self-correction live to a browser dashboard.

### Extra Things Added on Top of `v1`
1. **Two-Tier Gemini 4 Orchestration (`orchestrator/sre_agent.py`):**
   - **Tier 1 — `gemini-4-carbon` (`thinking_level="high"`):** Correlates Prometheus metrics, 5xx stack traces, `payment_engine.py`, and `config.yaml` into a structured JSON Root Cause Analysis.
   - **Tier 2 — `gemini-4-hydrogen` (`thinking_level="medium"`):** Multi-turn function-calling loop (`apply_and_verify_canary_patch`) that sees **Attempt #1** fail the `150ms` P99 speed gate (`~260ms`) and **self-corrects `config.yaml` on Attempt #2**.
2. **Dual-Mode API Key & Venue Failover:**
   - Added runtime API key resolution (paste into UI header or `.env` `GEMINI_API_KEY`) plus automatic failover to **Guided Local Canary Mode** so demos still run real subprocess verification even offline.
3. **FastAPI Control Plane & SSE Streaming (`orchestrator/main.py` & `run.py`):**
   - Single-command launcher (`python run.py`) mounting `/target/*` alongside `/api/status`, `/api/chaos/inject`, `/api/sre/remediate` (Server-Sent Events), `/api/sre/promote`, and `/api/demo/reset`.
   - Background realistic traffic loop (`UPI` + `CARD` checkouts) so metrics tick continuously.
4. **Initial 3-Column Dark Dashboard & E2E Test (`frontend/index.html`, `tests/test_end_to_end.py`):**
   - Live KPI cards (`5xx Error Rate`, `P99 Latency`, `₹ UPI Volume`, `₹ Revenue at Risk`), live reasoning trace, and colorized unified `git diff`.

---

## `v3` — Multi-Scenario Chaos, Multimodal Vision & Enterprise SRE Deliverables

**Goal of `v3`:** Prove to judges that SentinelSRE is a general-purpose autonomous SRE platform (not hardcoded to a single bug) and outputs real enterprise artifacts.

### Extra Things Added on Top of `v2`
1. **3 Selectable Production Chaos Scenarios (`orchestrator/chaos_scenarios.py`):**
   - **Scenario 1 (`upi_zero_mdr`):** UPI Zero-Fee `ZeroDivisionError` + `210ms` synchronous WAL flush.
   - **Scenario 2 (`card_key_drift`):** Card config schema drift (`KeyError: 'card_merchant_bps'`) + `195ms` retry storm.
   - **Scenario 3 (`cashback_overflow`):** Promo `150%` cashback multiplier bug (`RuntimeError`) + `205ms` lock contention.
2. **Multimodal Incident Screenshot Triage (`orchestrator/sre_agent.py`):**
   - Added optional image/screenshot attachment (`📷 Image` -> `types.Part.from_bytes`) so `gemini-4-carbon` can analyze Grafana/alert screenshots alongside logs and code.
3. **Auto-Immunize Regression Test Generation (`chaos_scenarios.py` & `sandbox_runner.py`):**
   - Extended sandbox allowlist to `tests/test_auto_immunize.py` so each scenario can ship permanent regression coverage alongside the code/config fix.
4. **Executive Post-Mortem Export & Real GitHub PR API (`orchestrator/github_pr.py`):**
   - Added `GET /api/sre/postmortem` to generate and download a complete **SEV-1 Incident Post-Mortem (`.md`)** with RCA, canary metrics, and unified diff.
   - Added `POST /api/sre/github-pr` to create a real Git branch (`sentinelsre/verified-fix-*`), commit the verified files, and open a live Pull Request on GitHub via REST API.

---

## `v4` — Interactive SRE Studio Polish & Post-Deploy Verification (Current Version)

**Goal of `v4`:** Make the 2-minute live pitch effortless for both technical and non-technical judges to follow at a glance.

### Extra Things Added on Top of `v3`
1. **5-Stage Live Sandbox Environment Visualizer (`frontend/index.html` & `sre_agent.py`):**
   - Displays real-time stage progression (`1. Provision Dir` -> `2. Clone 4 Files` with byte sizes -> `3. Inject AI Patch` -> `4. Pytest + 36-Req Load Gate` -> `5. Promote & Cleanup`).
2. **Live P99 Latency Sparkline & Plain-English Customer Feed:**
   - Added real-time latency trend visualization against the `150ms` SLA line plus human-readable payment stream cards and plain-English fix bullets (`plain_fix_bullets`).
3. **Crisp Light & Midnight Aurora Dual Theme + Interactive Story Drawer:**
   - Added 1-click theme switcher (`Crisp Light` default for bright projector screens + `Midnight Aurora` dark mode) and a collapsible **"How Demo Works (?)"** explainer banner.
4. **MTTR Stopwatch & Post-Deploy Canary Watch (`orchestrator/main.py`):**
   - Tracks exact autonomous **MTTR in seconds** (e.g., `~5.6s` vs `42m` manual SRE baseline).
   - After clicking **Approve & Go Live**, automatically fires 10 live verification checkouts against production and confirms `post_deploy_verified: true` (`10/10 Healthy`).
5. **Comprehensive Documentation (`README.md` & `flow.md`):**
   - Added architecture diagrams, API reference table, and a timed **2-Minute Judge Pitch Script**.

---

## Future `v5` Roadmap (Great for Judge Q&A!)

If a judge asks *"How would you evolve SentinelSRE into `v5` for production scale?"*:
1. **Kubernetes / Argo Rollouts Integration:** Swap the local directory canary runner for an ephemeral Kubernetes namespace or Cloud Run revision receiving 5% mirrored shadow traffic.
2. **OpenTelemetry Distributed Trace Correlation:** Feed cross-service Jaeger/Cloud Trace spans into `gemini-4-carbon`'s 1M-token window to pinpoint cascading upstream/downstream bottlenecks.
3. **ChatOps Approval Gate:** Post the verified canary scorecard + GitHub PR link directly into Slack / Google Chat / PagerDuty with a one-click **Merge** button.
