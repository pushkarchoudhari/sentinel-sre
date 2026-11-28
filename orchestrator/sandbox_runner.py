"""Isolated Ephemeral Canary Sandbox Runner.

Clones `target_service/` into an isolated temp workspace, applies candidate code/YAML
patches, runs `pytest`, spawns an isolated Python canary verification process that drives
36 concurrent async ASGI payment checkout requests against the sandboxed FastAPI app,
enforces Error-Rate & P99 Latency SLO gates, and produces unified GitOps diffs.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import uuid
from typing import Any

import yaml

ALLOWED_EDITABLE_FILES = {
    "payment_engine.py",
    "config.yaml",
    "app.py",
    "tests/test_auto_immunize.py",
}

CANARY_PROBE_SCRIPT = """
import asyncio
import json
import math
import time
import yaml
from target_service.app import app, CONFIG_PATH

async def asgi_call(asgi_app, method: str, path: str, body_obj=None):
    raw_body = json.dumps(body_obj).encode("utf-8") if body_obj is not None else b""
    headers = [(b"host", b"canary.local")]
    if body_obj is not None:
        headers.append((b"content-type", b"application/json"))
        headers.append((b"content-length", str(len(raw_body)).encode("ascii")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("canary.local", 80),
    }

    sent_req = False
    status_code = 500
    chunks = []

    async def receive():
        nonlocal sent_req
        if not sent_req:
            sent_req = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    try:
        await asgi_app(scope, receive, send)
    except Exception as exc:
        return 500, f"{type(exc).__name__}: {exc}"

    return status_code, b"".join(chunks).decode("utf-8", errors="replace")

def percentile(samples, pct):
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)

async def main():
    total_requests = 24
    concurrency = 6

    h_status, h_text = await asgi_call(app, "GET", "/healthz")
    if h_status != 200:
        print(json.dumps({
            "passed": False,
            "stage": "readiness_probe",
            "canary_port": "isolated-proc",
            "reason": f"/healthz returned HTTP {h_status}: {h_text[:300]}"
        }))
        return

    # Warm-up 1 request so cold module/YAML init isn't counted as steady-state P99
    await asgi_call(app, "POST", "/api/checkout", {"amount_inr": 500.0, "rail": "CARD", "promo_applied": False})

    cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    slo = cfg.get("slo_targets", {})
    max_error_pct = min(float(slo.get("max_error_rate_pct", 0.5)), 0.5)
    max_p99_ms = min(float(slo.get("max_p99_latency_ms", 150.0)), 150.0)

    sem = asyncio.Semaphore(concurrency)
    latencies = []
    errors_5xx = 0
    sample_errors = []

    async def fire_one(idx):
        nonlocal errors_5xx
        rail = "UPI" if idx % 4 != 0 else "CARD"
        payload = {
            "amount_inr": 1250.0 + (idx * 35.0),
            "rail": rail,
            "promo_applied": True,
            "merchant_id": f"CANARY_MERCH_{idx % 5}",
        }
        async with sem:
            t0 = time.perf_counter()
            status, body_text = await asgi_call(app, "POST", "/api/checkout", payload)
            dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            latencies.append(dt_ms)
            if status >= 500:
                errors_5xx += 1
                if len(sample_errors) < 3:
                    sample_errors.append(body_text[:240])

    await asyncio.gather(*(fire_one(i) for i in range(total_requests)))

    error_rate_pct = round((errors_5xx / total_requests) * 100.0, 2)
    p50_ms = percentile(latencies, 50)
    p95_ms = percentile(latencies, 95)
    p99_ms = percentile(latencies, 99)

    err_ok = error_rate_pct <= max_error_pct
    lat_ok = p99_ms <= max_p99_ms
    passed = err_ok and lat_ok

    reasons = []
    if not err_ok:
        reasons.append(f"Error rate {error_rate_pct}% exceeds SLO <= {max_error_pct}%. Errors: {sample_errors}")
    if not lat_ok:
        reasons.append(
            f"P99 latency {p99_ms}ms exceeds SLO <= {max_p99_ms}ms "
            "(inspect config.yaml `performance.ledger_sync_delay_ms` and `batch_settlement_enabled`)."
        )

    print(json.dumps({
        "passed": passed,
        "stage": "slo_load_gate",
        "canary_port": "isolated-proc",
        "requests_tested": total_requests,
        "errors_5xx": errors_5xx,
        "error_rate_pct": error_rate_pct,
        "p50_latency_ms": p50_ms,
        "p95_latency_ms": p95_ms,
        "p99_latency_ms": p99_ms,
        "slo_limits": {
            "max_error_rate_pct": max_error_pct,
            "max_p99_latency_ms": max_p99_ms,
        },
        "failure_reasons": reasons,
    }))

if __name__ == "__main__":
    asyncio.run(main())
"""


class CanarySandbox:
    """Manages an isolated sandbox clone of `target_service` for safe verification."""

    def __init__(self, repo_root: pathlib.Path) -> None:
        self.repo_root = repo_root
        self.live_service_dir = repo_root / "target_service"
        self.run_id = uuid.uuid4().hex[:8]
        self.sandbox_root = repo_root / ".sandbox_runs" / f"canary_{self.run_id}"
        self.sandbox_service_dir = self.sandbox_root / "target_service"

    def setup(self) -> pathlib.Path:
        self.sandbox_root.mkdir(parents=True, exist_ok=True)
        if self.sandbox_service_dir.exists():
            shutil.rmtree(self.sandbox_service_dir)
        shutil.copytree(
            self.live_service_dir,
            self.sandbox_service_dir,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
        )
        (self.sandbox_root / "pyproject.toml").write_text(
            '[tool.pytest.ini_options]\npythonpath = ["."]\n',
            encoding="utf-8",
        )
        return self.sandbox_root

    def cleanup(self) -> None:
        shutil.rmtree(self.sandbox_root, ignore_errors=True)

    def read_editable_files(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for filename in sorted(ALLOWED_EDITABLE_FILES):
            fpath = self.sandbox_service_dir / filename
            if fpath.exists():
                result[filename] = fpath.read_text(encoding="utf-8")
        return result

    def apply_patch(self, file_updates: dict[str, str]) -> dict[str, Any]:
        """Writes candidate file updates strictly inside the isolated sandbox."""
        applied: list[str] = []
        for raw_name, content in file_updates.items():
            norm_rel = raw_name.replace("\\", "/").lstrip("/")
            if norm_rel.startswith("target_service/"):
                norm_rel = norm_rel[len("target_service/") :]
            if norm_rel not in ALLOWED_EDITABLE_FILES:
                return {
                    "ok": False,
                    "error": f"Disallowed file '{raw_name}'. Allowed files: {sorted(ALLOWED_EDITABLE_FILES)}",
                }
            if norm_rel.endswith(".yaml"):
                try:
                    parsed = yaml.safe_load(content)
                    if not isinstance(parsed, dict):
                        return {"ok": False, "error": f"{norm_rel} must parse to a YAML mapping."}
                except Exception as exc:
                    return {"ok": False, "error": f"Invalid YAML syntax in {norm_rel}: {exc}"}
            if norm_rel.endswith(".py"):
                try:
                    compile(content, norm_rel, "exec")
                except SyntaxError as exc:
                    return {"ok": False, "error": f"Python SyntaxError in {norm_rel}: {exc}"}

            target_path = self.sandbox_service_dir / norm_rel
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(content, encoding="utf-8")
            applied.append(norm_rel)

        return {"ok": True, "applied_files": applied, "sandbox_id": self.run_id}

    def run_pytest_gate(self) -> dict[str, Any]:
        """Gate 1: Executes unit & regression test suite inside the sandbox."""
        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.sandbox_root)
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "--rootdir",
                str(self.sandbox_root),
                "-o",
                "pythonpath=.",
                "target_service/tests",
                "-q",
                "--tb=short",
            ],
            cwd=str(self.sandbox_root),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=25,
        )
        output = (proc.stdout + "\n" + proc.stderr).strip()
        return {
            "passed": proc.returncode == 0,
            "exit_code": proc.returncode,
            "output": output[-1800:],
        }

    async def run_pytest_gate_async(self) -> dict[str, Any]:
        """Gate 1 (non-blocking): Executes unit & regression test suite inside the sandbox."""
        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.sandbox_root)
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "pytest",
            "--rootdir",
            str(self.sandbox_root),
            "-o",
            "pythonpath=.",
            "target_service/tests",
            "-q",
            "--tb=short",
            cwd=str(self.sandbox_root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=25)
        output = (
            stdout_b.decode("utf-8", errors="replace")
            + "\n"
            + stderr_b.decode("utf-8", errors="replace")
        ).strip()
        return {
            "passed": proc.returncode == 0,
            "exit_code": proc.returncode,
            "output": output[-1800:],
        }

    async def run_canary_load_gate(self) -> dict[str, Any]:
        """Gate 2 & 3 (non-blocking): Runs isolated subprocess executing readiness + concurrent SLO load check."""
        probe_file = self.sandbox_root / "_run_canary_probe.py"
        probe_file.write_text(CANARY_PROBE_SCRIPT, encoding="utf-8")

        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.sandbox_root)

        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(probe_file),
            cwd=str(self.sandbox_root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=25)
        stdout_s = stdout_b.decode("utf-8", errors="replace")
        stderr_s = stderr_b.decode("utf-8", errors="replace")

        if proc.returncode != 0:
            err_msg = (stderr_s or stdout_s or "Unknown canary crash").strip()
            return {
                "passed": False,
                "stage": "readiness_probe",
                "canary_port": "isolated-proc",
                "reason": f"Canary process crashed (exit {proc.returncode}): {err_msg[-800:]}",
            }

        lines = [ln.strip() for ln in stdout_s.splitlines() if ln.strip()]
        if not lines:
            return {
                "passed": False,
                "stage": "readiness_probe",
                "canary_port": "isolated-proc",
                "reason": "Canary probe returned empty telemetry output.",
            }
        return json.loads(lines[-1])

    async def full_verification(self) -> dict[str, Any]:
        """Runs Pytest Gate followed by Live Canary Load & SLO Gate."""
        pytest_res = await self.run_pytest_gate_async()
        if not pytest_res["passed"]:
            return {
                "verified": False,
                "failed_gate": "pytest_unit_suite",
                "pytest": pytest_res,
                "canary_load": None,
            }

        load_res = await self.run_canary_load_gate()
        return {
            "verified": bool(load_res["passed"]),
            "failed_gate": None if load_res["passed"] else load_res["stage"],
            "pytest": pytest_res,
            "canary_load": load_res,
        }

    def compute_unified_diff(self) -> str:
        """Generates a GitOps unified diff between live `target_service/` and verified sandbox."""
        diffs: list[str] = []
        for filename in sorted(ALLOWED_EDITABLE_FILES):
            orig_path = self.live_service_dir / filename
            new_path = self.sandbox_service_dir / filename
            orig_lines = (
                orig_path.read_text(encoding="utf-8").splitlines(keepends=True)
                if orig_path.exists()
                else []
            )
            new_lines = (
                new_path.read_text(encoding="utf-8").splitlines(keepends=True)
                if new_path.exists()
                else []
            )
            if orig_lines != new_lines:
                patch = difflib.unified_diff(
                    orig_lines,
                    new_lines,
                    fromfile=f"a/target_service/{filename}",
                    tofile=f"b/target_service/{filename}",
                )
                diffs.append("".join(patch))
        return "\n".join(diffs).strip()

    def promote_to_live(self) -> list[str]:
        """Promotes verified sandbox files (including auto-generated tests) to live `target_service/`."""
        promoted: list[str] = []
        for filename in sorted(ALLOWED_EDITABLE_FILES):
            src = self.sandbox_service_dir / filename
            dst = self.live_service_dir / filename
            if src.exists():
                old_txt = dst.read_text(encoding="utf-8") if dst.exists() else None
                if src.read_text(encoding="utf-8") != old_txt:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    promoted.append(f"target_service/{filename}")
        return promoted
