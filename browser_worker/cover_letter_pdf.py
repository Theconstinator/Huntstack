"""Why: turns the cover letter text from the gateway into a PDF file, because forms like Personio and karriere.at
want the letter as an upload.

UPSTREAM: the job's cover_letter text and a Playwright instance. Uses its own headless Chromium, because page.pdf()
          does not work in a headed browser.
DOWNSTREAM: worker_main.py (adds the file to JobFiles before the adapter runs).
"""
from __future__ import annotations

import html
from pathlib import Path

from browser_worker.pre_submit_checks import company_file_slug
from browser_worker.worker_types import Job

_STYLE = "body{font-family:Helvetica,Arial,sans-serif;font-size:11pt;line-height:1.45;margin:0}p{margin:0 0 10pt}"


def render_cover_letter_pdf(playwright, job: Job, directory: Path) -> Path:
    """Why: writes Anschreiben_<company>.pdf (Cover_letter_ for English) into the job's temp dir and returns its path."""
    prefix = "Cover_letter" if job.language.lower().startswith("en") else "Anschreiben"
    path = directory / f"{prefix}_{company_file_slug(job.company)}.pdf"
    paragraphs = [p.strip() for p in job.cover_letter.replace("\r\n", "\n").split("\n\n") if p.strip()]
    body = "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in paragraphs)
    browser = playwright.chromium.launch(headless=True)
    try:
        page = browser.new_page()
        page.set_content(f"<html><head><meta charset='utf-8'><style>{_STYLE}</style></head><body>{body}</body></html>")
        page.pdf(path=str(path), format="A4", margin={"top": "25mm", "bottom": "25mm", "left": "25mm", "right": "25mm"})
    finally:
        browser.close()
    return path
