"""Why: takes full-page PNG screenshots, keeps a local copy, and returns a base64 PNG small enough for the gateway.

UPSTREAM: a Playwright page, Pillow for downscaling. DOWNSTREAM: submit_flow.py and worker_main.py.
"""
from __future__ import annotations

import base64
import io
import re
from pathlib import Path
from typing import Optional

from PIL import Image

MAX_BYTES = 1_500_000


def shrink_png(png: bytes, max_bytes: int = MAX_BYTES) -> bytes:
    """Why: scales a PNG down in 25% steps until it fits the size limit (stops at 300 px wide)."""
    img = Image.open(io.BytesIO(png)).convert("RGB")
    while len(png) > max_bytes and img.width > 300:
        img = img.resize((int(img.width * 0.75), int(img.height * 0.75)), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        png = buf.getvalue()
    return png


def capture(page, directory: Path, job_id: str, stage: str) -> Optional[str]:
    """Why: saves <job>_<stage>.png locally (git-ignored) and returns it as base64; None if the page is gone."""
    try:
        png = page.screenshot(full_page=True, type="png")
    except Exception:
        return None
    directory.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9]+", "_", job_id).strip("_")[:60] or "job"
    (directory / f"{safe}_{stage}.png").write_bytes(png)
    return base64.b64encode(shrink_png(png)).decode("ascii")
