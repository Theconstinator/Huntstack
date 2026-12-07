"""Why: an append-only local record of every real submit click, so a job is never applied to twice even when the result
call to n8n is lost (crash, network error, reboot) and the row comes back in a later claim.

UPSTREAM: submit_flow.finish_application writes "clicking" (fsynced) right before the real click; worker_main writes
          "outcome" (status after the click) and "reported" (after /result answered 2xx or 409, or during the replay
          400/404 with a note).
DOWNSTREAM: state/submit_journal.jsonl (git-ignored); worker_main refuses journaled job ids, sends a new id with an
            already-journaled apply URL to a human, and, at start, replays every click that was never reported.

One JSON object per line: {"id", "apply_url", "ts", "phase": "clicking"}, {"id", "ts", "phase": "outcome", "status",
"note"}, {"id", "ts", "phase": "reported"} (optionally with "note").
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

# Why: once the real click happened, nothing else is true: the application was either confirmed or may have been sent.
AFTER_CLICK_STATUSES = ("applied", "submitted_unconfirmed")
UNREPORTED_NOTE = "worker stopped after the submit click before the result was reported; check the mailbox"


class SubmitJournal:
    """Why: the only code that reads or appends to the submit journal file."""

    def __init__(self, path: Path):
        """Why: binds the journal to its file (created on the first write)."""
        self.path = Path(path)

    def entries(self) -> list[dict]:
        """Why: reads every complete line; a half-written last line (crash during a write) is skipped."""
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get("id"):
                out.append(entry)
        return out

    def _append(self, entry: dict) -> None:
        """Why: appends one line and fsyncs, so the entry survives a crash or power loss right after."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({**entry, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, ensure_ascii=False) + "\n"
        with open(self.path, "a+b") as f:
            f.seek(0, os.SEEK_END)
            if f.tell():  # start on a fresh line if a previous write was cut off mid-line
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    line = "\n" + line
            f.write(line.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())

    def record_clicking(self, job_id: str, apply_url: str) -> None:
        """Why: written right before the real submit click; from here on the job counts as possibly sent."""
        self._append({"id": job_id, "apply_url": apply_url, "phase": "clicking"})

    def record_outcome(self, job_id: str, status: str, note: str) -> None:
        """Why: keeps the status seen after the click, so a replay can report it instead of submitted_unconfirmed."""
        if status in AFTER_CLICK_STATUSES:
            self._append({"id": job_id, "phase": "outcome", "status": status, "note": note[:500]})

    def record_reported(self, job_id: str, note: str = "") -> None:
        """Why: marks the click as known to n8n (or rejected for good), so it is not replayed again; note says why."""
        self._append({"id": job_id, "phase": "reported", **({"note": note[:500]} if note else {})})

    def clicked(self, job_id: str) -> bool:
        """Why: true when a real submit click was journaled for this job id."""
        return any(e["id"] == job_id and e.get("phase") == "clicking" for e in self.entries())

    def seen(self, job_id: str) -> bool:
        """Why: true when this job id was already clicked or reported, so its page must never be opened again."""
        return any(e["id"] == job_id and e.get("phase") in ("clicking", "reported") for e in self.entries())

    def id_for_apply_url(self, job_id: str, apply_url: str) -> str:
        """Why: the id of another job whose submit was clicked for this apply URL ('' if none); a new id with the same
        URL may be a legitimate re-apply after a rejection, which a human must decide."""
        if not apply_url:
            return ""
        for e in self.entries():
            if e.get("phase") == "clicking" and e["id"] != job_id and e.get("apply_url") == apply_url:
                return e["id"]
        return ""

    def unreported(self) -> list[tuple[str, str, str]]:
        """Why: (id, status, note) for every click n8n never heard about; status is the recorded outcome if any."""
        clicked: dict[str, tuple[str, str]] = {}
        reported: set = set()
        for e in self.entries():
            phase = e.get("phase")
            if phase == "clicking":
                clicked.setdefault(e["id"], ("submitted_unconfirmed", UNREPORTED_NOTE))
            elif phase == "outcome" and e.get("status") in AFTER_CLICK_STATUSES:
                clicked[e["id"]] = (e["status"], str(e.get("note") or UNREPORTED_NOTE))
            elif phase == "reported":
                reported.add(e["id"])
        return [(job_id, status, note) for job_id, (status, note) in clicked.items() if job_id not in reported]
