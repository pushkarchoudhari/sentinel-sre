"""Automated Playwright Demo Recorder for SentinelSRE.

Spins up an isolated local SentinelSRE instance on port 8010 (so it never conflicts
with any open browser tab on port 8000), runs all 3 Chaos Engineering test cases
automatically in Google Chrome with Zero-Click Auto-Watchdog enabled, and encodes
a submission-ready HD MP4 (`SentinelSRE_Demo_Video.mp4`).
"""

from __future__ import annotations

import os
import pathlib
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from playwright.sync_api import sync_playwright

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW_VIDEO_DIR = REPO_ROOT / ".demo_video_tmp"
OUT_MP4 = REPO_ROOT / "SentinelSRE_Demo_Video.mp4"


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


REC_PORT = find_free_port()
APP_URL = f"http://127.0.0.1:{REC_PORT}"


def wait_for_server(url: str, timeout_s: float = 15.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/status", timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"Recording server did not become ready at {url}")


def run_demo_recording() -> pathlib.Path:
    if RAW_VIDEO_DIR.exists():
        shutil.rmtree(RAW_VIDEO_DIR)
    RAW_VIDEO_DIR.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT)
    server_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "orchestrator.main:app",
            "--app-dir",
            str(REPO_ROOT),
            "--host",
            "127.0.0.1",
            "--port",
            str(REC_PORT),
            "--log-level",
            "warning",
        ],
        cwd=str(REPO_ROOT),
        env=env,
    )

    try:
        wait_for_server(APP_URL)

        with sync_playwright() as p:
            browser = p.chromium.launch(
                channel="chrome",
                headless=True,
                args=["--window-size=1280,720"],
            )
            context = browser.new_context(
                viewport={"width": 1280, "height": 720},
                record_video_dir=str(RAW_VIDEO_DIR),
                record_video_size={"width": 1280, "height": 720},
            )
            page = context.new_page()
            page.on("pageerror", lambda err: print("BROWSER PAGEERROR:", err, flush=True))

            print("[1/5] Opening SentinelSRE Studio (Healthy Baseline)...", flush=True)
            page.goto(APP_URL, wait_until="networkidle")
            time.sleep(3.2)

            print("[2/5] Enabling Zero-Click Auto-Watchdog...", flush=True)
            page.click("#watchdogBtn")
            time.sleep(1.4)

            scenarios = [
                ("upi_zero_mdr", "Test Case 1: UPI Zero-Fee Crash + Slow Sync"),
                ("card_key_drift", "Test Case 2: Card Key Drift + Retry Storm"),
                ("cashback_overflow", "Test Case 3: Promo 150% Math Bug + Lock Wait"),
            ]

            for idx, (sc_id, label) in enumerate(scenarios, start=1):
                print(f"[{idx+2}/5] Running {label}...", flush=True)
                page.select_option("#scenarioSelect", sc_id)
                time.sleep(0.8)
                page.click("#btnChaos")

                # Wait until Auto-Watchdog completes sandbox verification & unlocks Step 3
                start_wait = time.time()
                clicked_backup = False
                while page.is_disabled("#btnPromote"):
                    elapsed = time.time() - start_wait
                    if elapsed > 4.0 and not clicked_backup:
                        badge = page.inner_text("#agentBadge")
                        if "Standby" in badge or "Verified" in badge:
                            print(f"  -> Triggering Step 2 directly (badge={badge})", flush=True)
                            page.click("#btnRemediate")
                            clicked_backup = True
                    if elapsed > 60.0:
                        print(
                            "  -> TIMEOUT STATE:",
                            page.inner_text("#agentBadge"),
                            page.inner_text("#verifyBadge"),
                            page.inner_text("#traceTimeline")[-200:],
                            flush=True,
                        )
                        raise TimeoutError(f"Scenario {sc_id} did not unlock Promote within 60s")
                    time.sleep(0.5)
                time.sleep(2.8)

                # Scroll verified diff pane so judges clearly see the fix + new immunization test
                page.evaluate(
                    "() => { const el = document.getElementById('remediationPane'); if (el) el.scrollTop = 260; }"
                )
                time.sleep(2.2)
                page.evaluate(
                    "() => { const el = document.getElementById('remediationPane'); if (el) el.scrollTop = 0; }"
                )
                time.sleep(1.0)

                # Click Step 3: Approve & Go Live
                page.click("#btnPromote")
                time.sleep(3.2)

            # Quick showcase of Midnight Aurora Dark Theme & back to Crisp Light
            page.click("#themeBtn")
            time.sleep(2.2)
            page.click("#themeBtn")
            time.sleep(1.8)

            video = page.video
            context.close()
            browser.close()

            raw_webm = pathlib.Path(video.path())
            print(f"Recorded raw video: {raw_webm} ({raw_webm.stat().st_size} bytes)", flush=True)

            ffmpeg = shutil.which("ffmpeg")
            if ffmpeg:
                print(f"Encoding universal H.264 MP4 -> {OUT_MP4}", flush=True)
                proc = subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-i",
                        str(raw_webm),
                        "-c:v",
                        "libx264",
                        "-pix_fmt",
                        "yuv420p",
                        "-crf",
                        "20",
                        "-movflags",
                        "+faststart",
                        str(OUT_MP4),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                if proc.returncode != 0:
                    print("ffmpeg stderr:", proc.stderr[-800:], file=sys.stderr)
                    raise RuntimeError("ffmpeg conversion failed")
                shutil.rmtree(RAW_VIDEO_DIR, ignore_errors=True)
                return OUT_MP4

            fallback_webm = REPO_ROOT / "SentinelSRE_Demo_Video.webm"
            shutil.copy2(raw_webm, fallback_webm)
            shutil.rmtree(RAW_VIDEO_DIR, ignore_errors=True)
            return fallback_webm
    finally:
        if server_proc.poll() is None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                server_proc.kill()


if __name__ == "__main__":
    out = run_demo_recording()
    print(f"DONE! Submission video saved at: {out} ({out.stat().st_size / (1024*1024):.2f} MB)")
