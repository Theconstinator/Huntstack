"""Why: locks down the submit journal and the worker's use of it: refusal of journaled jobs without opening a page,
the after-click status rule, reporting (2xx and 409 mark reported) and the startup replay.

UPSTREAM: browser_worker.submit_journal, browser_worker.worker_main, browser_worker.submit_flow. DOWNSTREAM: pytest.
"""
from browser_worker.gateway_client import GatewayError
from browser_worker.submit_flow import outcome_after_click
from browser_worker.submit_journal import SubmitJournal
from browser_worker.worker_main import process_claim, replay_unreported, report
from browser_worker.smoke_test_dry_run import FAKE_CANDIDATE, make_job
from browser_worker.worker_types import Claim, Outcome


class FakeResults:
    """Why: records /result calls and answers with a scripted HTTP status (200 or an error code)."""

    def __init__(self, status=200):
        """Why: `status` is what every call answers; None simulates a network failure."""
        self.status, self.calls = status, []

    def report_result(self, job_id, status, note, screenshot_b64=None):
        """Why: same signature as GatewayClient.report_result."""
        self.calls.append((job_id, status, note))
        if self.status != 200:
            raise GatewayError("result failed", self.status)


def test_seen_matches_id_and_unreported_uses_recorded_outcome(tmp_path):
    """Why: a journaled id is refused, another id with the same URL is only pointed out; replay reports the best
    status recorded after the click."""
    j = SubmitJournal(tmp_path / "j.jsonl")
    assert not j.seen("a") and j.id_for_apply_url("other", "https://x/1") == ""
    j.record_clicking("a", "https://x/1")
    assert j.seen("a") and not j.seen("other") and j.clicked("a") and not j.clicked("other")
    assert j.id_for_apply_url("other", "https://x/1") == "a" and j.id_for_apply_url("a", "https://x/1") == ""
    assert j.id_for_apply_url("other", "") == ""
    assert j.unreported() == [("a", "submitted_unconfirmed", j.unreported()[0][2])]
    j.record_outcome("a", "applied", "confirmation text shown")
    j.record_outcome("a", "failed", "ignored: not a status allowed after a click")
    assert j.unreported() == [("a", "applied", "confirmation text shown")]
    j.record_reported("a")
    assert j.unreported() == [] and j.seen("a")


def test_half_written_line_is_skipped_and_next_entry_starts_on_a_new_line(tmp_path):
    """Why: a crash in the middle of a write must not hide or corrupt later entries."""
    path = tmp_path / "j.jsonl"
    path.write_text('{"id": "a", "phase": "clicking"}\n{"id": "b", "pha')
    j = SubmitJournal(path)
    j.record_clicking("c", "https://x/3")
    assert [e["id"] for e in j.entries()] == ["a", "c"]


def test_journaled_job_is_refused_without_opening_a_page(tmp_path):
    """Why: pw and browser are None, so any attempt to open the page would crash the test."""
    j = SubmitJournal(tmp_path / "j.jsonl")
    job = make_job("other", "https://jobs.example.com/1")
    j.record_clicking(job.id, job.apply_url)
    outcome = process_claim(None, None, None, None, j, Claim(job=job, candidate=FAKE_CANDIDATE, dry_run=False))
    assert outcome.status == "submitted_unconfirmed" and "already in local submit journal" in outcome.note


def test_same_apply_url_under_new_id_needs_human_without_opening_a_page(tmp_path):
    """Why: a re-apply after a rejection gets a new id but the same URL; a human decides, nothing is opened (N2)."""
    j = SubmitJournal(tmp_path / "j.jsonl")
    job = make_job("other", "https://jobs.example.com/1")
    j.record_clicking("older-id", job.apply_url)
    j.record_reported("older-id")
    outcome = process_claim(None, None, None, None, j, Claim(job=job, candidate=FAKE_CANDIDATE, dry_run=False))
    assert outcome.status == "needs_human" and outcome.note == "apply_url already submitted under id older-id"


def test_after_click_only_applied_or_unconfirmed():
    """Why: a failure after the real click must never be reported as failed (it would be retried as a fresh job)."""
    assert outcome_after_click(Outcome("applied", "ok")).status == "applied"
    folded = outcome_after_click(Outcome("failed", "TimeoutError: x"))
    assert folded.status == "submitted_unconfirmed" and "failed: TimeoutError" in folded.note


def test_report_marks_reported_on_2xx_and_409_only(tmp_path):
    """Why: 409 means n8n already has a final status; any other error leaves the click for the replay."""
    for status, expect_reported in ((200, True), (409, True), (500, False), (None, False)):
        j = SubmitJournal(tmp_path / f"j{status}.jsonl")
        j.record_clicking("a", "https://x/1")
        assert report(FakeResults(status), j, "a", Outcome("applied", "ok")) is expect_reported
        assert (j.unreported() == []) is expect_reported


def test_replay_reports_unreported_clicks_and_keeps_failures(tmp_path):
    """Why: on start every unreported click is sent; a failing gateway keeps it for the next start."""
    j = SubmitJournal(tmp_path / "j.jsonl")
    j.record_clicking("a", "https://x/1")
    j.record_clicking("b", "https://x/2")
    j.record_reported("b")
    replay_unreported(FakeResults(None), j)
    assert [u[0] for u in j.unreported()] == ["a"]
    gw = FakeResults(200)
    replay_unreported(gw, j)
    assert [c[:2] for c in gw.calls] == [("a", "submitted_unconfirmed")] and j.unreported() == []


def test_replay_treats_400_and_404_as_final_with_a_note(tmp_path, caplog):
    """Why: an id the gateway rejects will be rejected at every start; replaying it forever helps nobody (N3)."""
    for code in (400, 404):
        j = SubmitJournal(tmp_path / f"j{code}.jsonl")
        j.record_clicking("a", "https://x/1")
        replay_unreported(FakeResults(code), j)
        assert j.unreported() == [] and j.entries()[-1]["note"] == f"gateway rejected: {code}"
    assert "gateway rejected: 404" in caplog.text


def test_400_outside_the_replay_leaves_the_click_for_the_replay(tmp_path):
    """Why: only the replay gives up on 400/404; a live report keeps the click so the replay tries once more."""
    j = SubmitJournal(tmp_path / "j.jsonl")
    j.record_clicking("a", "https://x/1")
    assert report(FakeResults(400), j, "a", Outcome("applied", "ok")) is False
    assert [u[0] for u in j.unreported()] == ["a"]
