"""Single-command launcher for SentinelSRE (works both locally and on Google Cloud Run)."""

from __future__ import annotations

import os
import uvicorn

if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    print(f"\n[SentinelSRE] Command Center starting on http://{host}:{port}\n", flush=True)
    uvicorn.run("orchestrator.main:app", host=host, port=port, reload=False)
