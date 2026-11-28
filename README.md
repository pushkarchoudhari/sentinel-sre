# SentinelSRE — Autonomous Sandbox-Verified SRE & Payment Reliability Studio

**SentinelSRE** is an autonomous Site Reliability Engineering (SRE) platform powered by **Gemini 4 (`gemini-4-carbon` + `gemini-4-hydrogen`)**. Instead of acting as a passive chatbot that guesses untested code fixes during production outages, SentinelSRE **provisions an isolated ephemeral sandbox**, clones the failing microservice, runs **`pytest` + concurrent payment load tests**, **self-corrects when hidden latency SLO regressions fail**, **writes a permanent regression unit test into the PR**, and unlocks live promotion only after every gate turns green.

> **Zero Docker / Zero Kubernetes Required:** Runs 100% natively in Python on Windows, macOS, or Linux—reliable on hackathon Wi-Fi and effortless to demo or extend.

---

## Complete Feature Matrix (Everything Built)

| Feature | What It Does |
| :--- | :--- |
| **1. Multi-Scenario Chaos Engine (3 Bugs)** | Pick from **3 distinct production outages** in the UI dropdown (proving remediation is never hardcoded): **(1)** UPI Zero-Fee `ZeroDivisionError` + `210ms` WAL lag, **(2)** Card Config Key Drift `KeyError` + `195ms` retry storm, **(3)** Promo `150%` Cashback Math `RuntimeError` + `205ms` lock wait. |
| **2. Two-Tier Gemini 4 Orchestration** | **`gemini-4-carbon`** (`thinking_level="high"`) performs deep structured Root Cause Analysis; **`gemini-4-hydrogen`** (`thinking_level="medium"`) runs iterative function-calling patches inside the isolated sandbox with automatic offline Guided Sandbox failover if no key is set. |
| **3. Multimodal Alert Screenshot Input (`📷 Image`)** | Upload any error page, terminal stack trace, or monitoring dashboard screenshot right next to Step 2—passed directly as image bytes (`types.Part.from_bytes`) into `gemini-4-carbon` alongside Prometheus `/metrics` and source code. |
| **4. Live 5-Stage Ephemeral Sandbox Visualizer** | Real-time visual pipeline showing **`1. Provision Dir` → `2. Clone Service` → `3. Patch + Immunize` → `4. Isolated Load Test` → `5. Promote & Cleanup`**, displaying the live `canary_<id>` path and cloned file pills (`app.py`, `payment_engine.py`, `config.yaml`, `tests/`). |
| **5. Closed-Loop Self-Correction Gate** | **Attempt #1** fixes the 5xx code crash (`0%` errors, `pytest` passes) *but is automatically blocked by the 150ms P99 Speed Gate* (`~255ms`). **Attempt #2** reads the failed telemetry, tunes `config.yaml` (`12ms` async batching), and passes all concurrent load checks! |
| **6. Self-Immunizing Codebase** | Automatically generates a brand-new permanent regression unit test (`target_service/tests/test_auto_immunize.py`), verifies `3/3` `pytest` tests inside the sandbox, and includes the new test file directly in the Pull Request diff so CI blocks the bug forever. |
| **7. Zero-Click Auto-Watchdog (`⚡ Auto-Watchdog`)** | Toggle **ON** for true ambient autonomy: monitors live SLO burn in the background and automatically launches sandbox diagnosis & healing within ~1.5 seconds of any outage—hands-free. |
| **8. Live Voice War-Room + Voice Commands** | Toggle **`🔊 Voice: ON`** to hear real-time spoken incident briefings, and click **`🎙️ Voice Cmd`** to issue hands-free commands (*"Approve and deploy"*, *"Fix outage"*, *"Inject outage"*, *"Reset"*). |
| **9. Live Benchmark Scorecard** | Always-visible **"Standard Single-Prompt AI vs. SentinelSRE"** comparison card in Column 3 that updates dynamically with real Attempt #1 vs. Attempt #2 millisecond latency proof. |
| **10. Real-Time P99 Sparkline & Friendly Feed** | Animated SVG latency chart vs. the dashed `150ms SLA` threshold, human-readable UPI/Card payment cards, raw Prometheus `/metrics` tab, **Crisp Light / Midnight Aurora** theme switcher, and an in-app **`Guide (?)`** drawer. |
| **11. Post-Deploy Watch, Post-Mortem & GitHub PR** | Tracks exact **Autonomous MTTR** (vs. `42m` manual baseline), runs a **10-payment Post-Deploy Canary Watch** (`✓ 10/10 Healthy`), exports a **1-click SEV-1 Post-Mortem (`.md`)**, and opens a **real GitHub Pull Request** via the GitHub REST API. |
| **12. Automated 3-Scenario HD Video Recorder** | Playwright + `ffmpeg` script (`scripts/record_demo_video.py`) that runs all 3 chaos scenarios automatically in Chrome and encodes a 720p H.264 submission video (`SentinelSRE_Demo_Video.mp4`). |

---

## System Architecture

```mermaid
flowchart LR
    T["Live UPI & Card Traffic"] --> P["Target Payment Service (/target/*)"]
    P --> M["Prometheus /metrics + JSON Logs + Sparkline"]
    IMG["Optional Error Screenshot (📷 Image)"] --> C["gemini-4-carbon (Multimodal High-Thinking RCA)"]
    M --> C
    C --> H["gemini-4-hydrogen (Iterative Tool-Calling Loop)"]
    H <--> SB["Isolated Sandbox (.sandbox_runs/canary_<id>)\n1. AST & YAML Policy Guardrails\n2. Pytest + Auto-Generated Regression Test\n3. Concurrent Load & P99 <= 150ms SLO Gate"]
    SB -->|"Verified Green"| OUT["Benchmark Scorecard + Unified Git Diff\n+ SEV-1 Post-Mortem (.md) + Real GitHub PR"]
    OUT -->|"Approve & Go Live (Click or Voice)"| P
```

---

## Project Structure

```text
sentinel-sre/
├── run.py                             # Single-command launcher (http://127.0.0.1:8000)
├── flow.md                            # Detailed architecture, bug stories & 2-min pitch script
├── pyproject.toml                     # Pytest & package configuration
├── requirements.txt                   # Python dependencies
├── .env.example                       # Template for GEMINI_API_KEY & optional GITHUB_TOKEN
├── SentinelSRE_Demo_Video.mp4         # Recorded 720p HD demo video covering all 3 test cases
├── target_service/                    # Live UPI & Card Payment Gateway microservice
│   ├── app.py                         # /api/checkout, /healthz, /metrics, /telemetry/summary
│   ├── payment_engine.py              # Settlement, MDR fee & promo cashback calculation
│   ├── config.yaml                    # Fee rules, batch settlement & SLO thresholds
│   └── tests/
│       └── test_payment_service.py    # Core unit & Zero-MDR regression test suite
├── orchestrator/                      # SentinelSRE Autonomous Control Plane
│   ├── main.py                        # FastAPI server, SSE stream, chaos, promote, PR & postmortem APIs
│   ├── chaos_scenarios.py             # 3 chaos fault scenarios + auto-immunize test templates
│   ├── sandbox_runner.py              # Ephemeral directory clone, async pytest & load SLO verifier
│   ├── sre_agent.py                   # Gemini 4 Carbon + Hydrogen loop (+ guided failover)
│   └── github_pr.py                   # SEV-1 Post-Mortem builder & GitHub REST PR creator
├── frontend/
│   └── index.html                     # Crisp Light / Midnight Aurora SRE Studio UI
├── scripts/
│   └── record_demo_video.py           # Automated Chrome Playwright + ffmpeg MP4 demo recorder
└── tests/
    └── test_end_to_end.py             # Parametrized E2E tests across all 3 chaos scenarios
```

---

## Quickstart & Step-by-Step Usage

### 1. Install Dependencies
```powershell
cd "C:\Users\Net 123\.gemini\antigravity\scratch\sentinel-sre"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Configure Your Gemini API Key *(Optional for Local Testing)*
* **Option A (`.env` file):** Copy `.env.example` to `.env` and set `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/apikey).
* **Option B (Browser UI):** Paste your key directly into the header input box at runtime (badge turns green: `Live Gemini 4 Key`).
* **Option C (Offline / Guided Mode):** Leave blank to run the Guided Local Canary verifier—still executes the 100% real sandbox clone, real `pytest`, real concurrent load test rejection on Attempt #1, real self-correction on Attempt #2, and real `git diff`.

### 3. Launch SentinelSRE Studio
```powershell
.\.venv\Scripts\python.exe run.py
```
Open **http://127.0.0.1:8000** in Chrome:
1. *(Optional)* Toggle **`⚡ Auto-Watchdog: ON`** for hands-free healing and **`🔊 Voice: ON`** for spoken war-room briefings.
2. Select any of the **3 chaos bugs** from the dropdown and click **`Step 1: Inject Outage`** (watch the P99 sparkline spike red and customer payments fail).
3. *(Optional)* Attach an error screenshot via **`📷 Image`**, then click **`Step 2: Sandbox & Fix`** *(or let Auto-Watchdog trigger it automatically!)*.
4. Watch the **5-Stage Sandbox Visualizer** create `canary_<id>`, block Attempt #1 for slow `>150ms` speed, verify Attempt #2 green, and add `tests/test_auto_immunize.py`.
5. Click **`Step 3: Approve & Go Live`** *(or click **`🎙️ Voice Cmd`** and say **"Approve and deploy"**)*, watch the **Post-Deploy Canary Watch (`10/10 Healthy`)**, and click **`Download Post-Mortem (.md)`** or **`Open Real GitHub PR`**.

---

## Automated Tests & Demo Video Recording

### Run Full Verification Suite (`5 passed`)
Tests unit checks plus end-to-end multi-attempt self-correction, immunization test generation, and Post-Mortem export across all 3 chaos scenarios:
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### Re-Record the 720p HD Submission Video
Automatically launches Chrome, enables Auto-Watchdog, executes all 3 chaos scenarios + theme showcase, and encodes `SentinelSRE_Demo_Video.mp4`:
```powershell
.\.venv\Scripts\python.exe scripts\record_demo_video.py
```
