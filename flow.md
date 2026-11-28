# SentinelSRE — Complete System Flow & Judge Demo Guide (`flow.md`)

This guide documents **how every step of SentinelSRE works**, the **plain-English story behind all 3 chaos bugs**, how the **Ephemeral Sandbox** is created and verified, how your **Gemini API key** is used, and the exact **2-minute script** for hackathon judges.

---

## 1. End-to-End Execution Flow

```mermaid
flowchart TD
    A["Background UPI + Card Traffic"] --> B["Target Payment Service (/target/api/checkout)"]
    B --> C["Live Sparkline Chart + Payment Feed + Prometheus /metrics"]
    C -->|"Step 1: Select Bug 1 / 2 / 3 & Inject Outage"| D["SEV-1 Outage: 5xx Crashes + P99 Speed > 250ms"]
    D -->|"Step 2: Sandbox & Fix (+ Optional Screenshot)"| E["Tier 1: gemini-4-carbon (High-Thinking Multimodal RCA)"]
    E --> F["Stage 1 & 2: Create .sandbox_runs/canary_<id>/ & Clone 4 Service Files"]
    F --> G["Tier 2: gemini-4-hydrogen — Attempt #1 (Fixes Code Crash Only)"]
    G --> H["Stage 3 & 4: Pytest PASSES, 0% Crashes, BUT 36-Req Speed = ~255ms (>150ms SLA!)"]
    H -->|"Sandbox Blocks Slow PR -> Self-Correct"| I["Tier 2: gemini-4-hydrogen — Attempt #2 (Tunes config.yaml)"]
    I --> J["Stage 4 Re-Run: Pytest PASSES + 36/36 Payments OK at ~18ms P99!"]
    J --> K["Unlocks GitOps Diff + MTTR Timer + Post-Mortem (.md) + Real GitHub PR"]
    K -->|"Step 3: Approve & Go Live"| L["Stage 5: Promote to Prod, Verify 10/10 Post-Deploy Checkouts & Destroy Sandbox"]
```

---

## 2. Plain-English Explanation of the 3 Outage Scenarios

Every scenario in `orchestrator/chaos_scenarios.py` simulates a realistic bad deployment containing **two separate mistakes**—a **Code Crash Bug** in `payment_engine.py` and a **Hidden Database Speed Bug** in `config.yaml`:

### Bug 1: UPI Zero-Fee Crash + Slow Sync (`v2.4.1-upi-crash`)
* **What breaks:** Indian UPI mandates **₹0 merchant fee** (`upi_zero_mdr_bps: 0`), whereas Cards charge `0.30%`. The bad update computes `cashback / fee` without checking if `fee == 0`—crashing every UPI payment with `ZeroDivisionError`! Meanwhile, `config.yaml` disables batch writes and adds a `210ms` synchronous disk wait.
* **Why Attempt #1 gets blocked:** Fixing `if fee_inr > 0` stops all crashes (`0%` errors), *but the 36-payment sandbox load test catches that P99 checkout speed is ~260ms (above our 150ms SLA limit)*—forcing Attempt #2 to fix `config.yaml` too!

### Bug 2: Card Config Key Drift + Retry Lag (`v2.4.2-schema-drift`)
* **What breaks:** Developer writes `rules["card_merchant_bps"]` in `payment_engine.py`, but `config.yaml` names that field `standard_mdr_bps`. Every Card payment crashes with `KeyError`, while retry delay slows checkouts above `240ms`.
* **Self-correction:** Attempt #1 fixes the key lookup; Attempt #2 restores `12ms` async batching after the sandbox catches the speed violation.

### Bug 3: Promo 150% Cashback Math Overflow + Lock Contention (`v2.4.3-promo-overflow`)
* **What breaks:** Developer forgets `/ 100.0` when computing `1.5%` cashback—multiplying the payment by `1.5x` (`150%` cashback!) and raising `RuntimeError` because cashback exceeds the order amount, paired with a `205ms` lock wait in `config.yaml`.
* **Self-correction:** Attempt #1 restores `(cashback_pct / 100.0)`; Attempt #2 resolves the `config.yaml` lock contention so P99 drops under `150ms`.

---

## 3. How the Isolated Sandbox Lifecycle Works (5 Stages in UI)

When you click **`Step 2: Sandbox & Fix`**, `orchestrator/sandbox_runner.py` executes 5 visible stages without touching live production traffic:

1. **Stage 1 — Provision Directory:** Creates a unique isolated workspace at `.sandbox_runs/canary_<8-char-id>/` with its own isolated `pyproject.toml` so imports never leak into production.
2. **Stage 2 — Clone Service:** Copies `app.py`, `payment_engine.py`, `config.yaml`, and `tests/test_payment_service.py` into the sandbox and displays their live byte counts in the UI.
3. **Stage 3 — Inject AI Patch & Guardrails:** Validates that edits only touch allowlisted files, checks Python AST syntax (`compile()`) and YAML validity, and enforces anti-cheat rules (preventing the AI from weakening `max_p99_latency_ms: 150.0`).
4. **Stage 4 — Isolated Unit + 36-Payment Load Test:**
   * Spawns a separate child Python process running `pytest` on the sandbox clone.
   * Spawns an isolated canary probe firing **36 concurrent UPI & Card checkouts** (`concurrency=9`) and computes real `error_rate_pct`, `P50`, `P95`, and `P99` latency.
5. **Stage 5 — Promote, Post-Deploy Watch & Cleanup:** When you click **`Step 3: Approve & Go Live`**, verified files are copied to `target_service/`, the live service hot-reloads, 10 post-deploy checkouts are verified (`✓ Post-Deploy Canary Watch: 10/10 Healthy`), and `.sandbox_runs/canary_<id>/` is deleted cleanly.

---

## 4. How Your Gemini 4 API Key Is Used

* **SDK & Models (`orchestrator/sre_agent.py`):**
  * Uses `from google import genai` -> `client = genai.Client(api_key=...)`.
  * **`gemini-4-carbon`** (`thinking_level="high"`): Synthesizes structured JSON RCA from Prometheus metrics, logs, source code, and optional uploaded screenshot bytes (`types.Part.from_bytes`).
  * **`gemini-4-hydrogen`** (`thinking_level="medium"`): Runs multi-turn tool calling (`apply_and_verify_canary_patch`), preserving Gemini 4 thought signatures across turns.
* **Automatic Venue Failover:** If `GEMINI_API_KEY` is not set yet—or if conference Wi-Fi/quota fails mid-pitch—`sre_agent.py` seamlessly fails over to `_run_guided_canary_demo()`, which still executes the **100% real sandbox file clone, real `pytest` subprocess, real 36-payment load test rejection on Attempt #1, and real verification on Attempt #2**.

---

## 5. Backend API Reference (`orchestrator/main.py`)

| Endpoint | Method | Purpose |
| :--- | :--- | :--- |
| `/` | `GET` | Serves the SentinelSRE Studio UI (`frontend/index.html`) |
| `/api/status` | `GET` | Live KPIs, alerts, payment feed, Prometheus `/metrics`, and active mode |
| `/api/chaos/inject` | `POST` | Injects `upi_zero_mdr`, `card_key_drift`, or `cashback_overflow` |
| `/api/sre/remediate` | `POST` | Runs the autonomous SRE loop and streams live progress via **SSE** |
| `/api/sre/promote` | `POST` | Promotes verified sandbox files, runs 10-req Post-Deploy Watch & cleans up |
| `/api/sre/postmortem` | `GET` | Downloads the generated SEV-1 Post-Mortem Markdown file (`.md`) |
| `/api/sre/github-pr` | `POST` | Creates a branch and opens a real Pull Request on GitHub via REST API |
| `/api/demo/reset` | `POST` | Resets service back to clean `v2.4.0-stable` baseline |
| `/target/metrics` | `GET` | Raw Prometheus exposition metrics from the payment service |

---

## 6. Winning 2-Minute Judge Pitch Script (With Voice + Watchdog!)

* **0:00 – 0:20 (Setup & Hook):** Turn on **`⚡ Auto-Watchdog: ON`** and **`🔊 Voice: ON`** in the top header. Say: *"Existing AI tools just guess untested code snippets when payments break. SentinelSRE is an autonomous, self-immunizing SRE agent built on Gemini 4 Carbon and Hydrogen."*
* **0:20 – 0:40 (Hands-Free Trigger):** Ask the judge: *"Pick any of these 3 production bugs!"* Click **`Step 1: Inject Outage`**—and **take your hands off the mouse!** Watchdog automatically detects the SLO burn within 2 seconds, speaks the war-room alert aloud, and spins up `canary_<id>`.
* **0:40 – 1:30 (Self-Correction + Codebase Immunization):**
  * Point out **Attempt #1** getting blocked by the 36-payment P99 speed gate (`>150ms`) while the **Standard AI vs. SentinelSRE Scorecard** proves a normal AI tool would have shipped slow code to prod!
  * Point out **Attempt #2** tuning `config.yaml` *and* generating a brand-new permanent CI guard (`tests/test_auto_immunize.py`) right inside the Pull Request diff!
* **1:30 – 2:00 (Voice Approval & Post-Mortem Close):** Click **`🎙️ Voice Cmd`**, speak ***"Approve and deploy!"***, watch the P99 chart drop flat green (`10/10 Post-Deploy Healthy`), and click **`Download Post-Mortem (.md)`**!
