"""Why: one place that defines the data shapes passed between the gateway, the worker loop and the adapters,
so no module has to guess dictionary keys.

UPSTREAM: none (plain dataclasses); filled from the gateway's claim JSON by gateway_client.py.
DOWNSTREAM: gateway_client.py, worker_main.py, pre_submit_checks.py, submit_flow.py and every adapter in adapters/.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Optional

# Why: the only status words the gateway's /result endpoint accepts.
RESULT_STATUSES = (
    "applied", "filled_dry_run", "needs_captcha", "needs_human", "failed", "submitted_unconfirmed",
)


def _from_claim_json(cls, data: dict):
    """Why: shared by Job and Candidate; keeps only the dataclass fields, missing keys become empty strings."""
    return cls(**{f.name: str(data.get(f.name) or "") for f in fields(cls)})


@dataclass(frozen=True)
class Job:
    id: str
    company: str
    title: str
    url: str
    apply_url: str
    channel: str
    language: str
    cover_letter: str
    cv_file_name: str
    cv_pdf_base64: str

    @classmethod
    def from_gateway(cls, data: dict) -> "Job":
        """Why: builds a Job from the claim JSON, tolerating missing keys (they become empty strings)."""
        return _from_claim_json(cls, data)


@dataclass(frozen=True)
class Candidate:
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    phone: str = ""
    city: str = ""
    postcode: str = ""
    country: str = ""
    linkedin: str = ""
    salary_expectation: str = ""
    notice_period: str = ""
    work_permit: str = ""
    german_level: str = ""
    citizenship: str = ""
    available_from: str = ""

    @classmethod
    def from_gateway(cls, data: dict) -> "Candidate":
        """Why: builds a Candidate from the claim JSON, tolerating missing keys (they become empty strings)."""
        return _from_claim_json(cls, data)

    def available_keys(self) -> list[str]:
        """Why: tells the field-mapping model which candidate keys have a value, without revealing the values."""
        return [f.name for f in fields(self) if getattr(self, f.name).strip()]


@dataclass(frozen=True)
class Claim:
    job: Job
    candidate: Candidate
    dry_run: bool


@dataclass
class Outcome:
    status: str
    note: str
    screenshot_b64: Optional[str] = None


@dataclass
class JobFiles:
    directory: Path
    cv_path: Path
    letter_path: Optional[Path] = None


class JobTimeout(TimeoutError):
    """Raised by Deadline.check when a job ran out of time; caught by worker_main like any other crash."""


@dataclass
class Deadline:
    """Why: a cooperative time limit for one job. It is checked between steps in our own code, never raised from a
    signal inside a Playwright call, so the browser context is always closed cleanly."""
    seconds: float
    started: float = field(default_factory=time.monotonic)

    def expired(self) -> bool:
        """Why: lets loops stop waiting once the job's time is used up."""
        return time.monotonic() - self.started > self.seconds

    def check(self, stage: str) -> None:
        """Why: stops a slow job at a safe point (between steps), naming the step for the result note."""
        if self.expired():
            raise JobTimeout(f"job exceeded {self.seconds:.0f}s ({stage})")


@dataclass
class AdapterContext:
    page: Any  # playwright.sync_api.Page
    job: Job
    candidate: Candidate
    dry_run: bool  # already combines the job's dry_run with the local HUNTSTACK_ALLOW_SUBMIT and HUNTSTACK_SUBMIT_CHANNELS
    files: JobFiles
    gateway: Any  # GatewayClient (only the generic filler calls ask_llm)
    screenshot_dir: Path
    journal: Any  # SubmitJournal: written before the real submit click
    deadline: Deadline
    dry_run_reason: str = "dry run"  # why submit is not clicked, shown in the filled_dry_run note
