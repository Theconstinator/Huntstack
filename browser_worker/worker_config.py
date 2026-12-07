"""Why: reads the worker's settings from browser_worker/.env (git-ignored) so no secret or URL is hard-coded.

UPSTREAM: browser_worker/.env (see .env.example), loaded with python-dotenv; real environment variables win.
DOWNSTREAM: worker_main.py (builds the GatewayClient, the browser and the submit journal from it).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

WORKER_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class WorkerConfig:
    gateway_url: str
    gateway_key: str
    gateway_header: str
    worker_id: str
    max_jobs_per_run: int
    headless: bool
    pace_min_seconds: float
    pace_max_seconds: float
    screenshot_dir: Path
    state_dir: Path
    allow_submit: bool  # second guard next to each job's dry_run: only HUNTSTACK_ALLOW_SUBMIT=yes lets the worker submit
    submit_channels: frozenset  # third guard: adapter names (e.g. karriere_at) allowed to submit; empty means none


def load_config() -> WorkerConfig:
    """Why: single entry point that validates the required gateway settings before any browser starts."""
    load_dotenv(WORKER_DIR / ".env")
    url = os.environ.get("HUNTSTACK_GATEWAY_URL", "").strip().rstrip("/")
    key = os.environ.get("HUNTSTACK_GATEWAY_KEY", "").strip()
    if not url or not key:
        raise SystemExit("HUNTSTACK_GATEWAY_URL and HUNTSTACK_GATEWAY_KEY must be set in browser_worker/.env")
    return WorkerConfig(
        gateway_url=url,
        gateway_key=key,
        gateway_header=os.environ.get("HUNTSTACK_GATEWAY_HEADER", "X-Huntstack-Key").strip() or "X-Huntstack-Key",
        worker_id=os.environ.get("HUNTSTACK_WORKER_ID", "mac-worker").strip() or "mac-worker",
        max_jobs_per_run=int(os.environ.get("MAX_JOBS_PER_RUN", "10")),
        headless=os.environ.get("HEADLESS", "true").strip().lower() != "false",
        pace_min_seconds=float(os.environ.get("PACE_MIN_SECONDS", "20")),
        pace_max_seconds=float(os.environ.get("PACE_MAX_SECONDS", "60")),
        screenshot_dir=WORKER_DIR / "screenshots",
        state_dir=WORKER_DIR / "state",
        allow_submit=os.environ.get("HUNTSTACK_ALLOW_SUBMIT", "").strip().lower() == "yes",
        submit_channels=frozenset(c.strip().lower() for c in os.environ.get("HUNTSTACK_SUBMIT_CHANNELS", "").split(",")
                                  if c.strip()),
    )
