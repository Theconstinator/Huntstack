"""Why: checks the guards around a run that need no form fixture: the second submit switch (HUNTSTACK_ALLOW_SUBMIT),
the cooperative job deadline, the confirmation wording, and blocked hosts after a redirect.

UPSTREAM: worker_config, worker_main, worker_types.Deadline, submit_flow, page_helpers. DOWNSTREAM: pytest.
"""
import types
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from browser_worker import worker_config
from browser_worker.page_helpers import open_page
from browser_worker.pre_submit_checks import PreSubmitError
from browser_worker.smoke_test_dry_run import FAKE_CANDIDATE, make_job
from browser_worker.submit_flow import CONFIRMED, finish_application
from browser_worker.worker_main import dry_run_reason
from browser_worker.worker_types import Claim, Deadline, JobTimeout


@pytest.mark.parametrize("value,allowed", [("yes", True), ("YES", True), ("true", False), ("", False), (None, False)])
def test_allow_submit_needs_exactly_yes(monkeypatch, tmp_path, value, allowed):
    """Why: only the explicit word yes in .env enables real submits."""
    monkeypatch.setattr(worker_config, "WORKER_DIR", tmp_path)  # no real .env is read
    monkeypatch.setenv("HUNTSTACK_GATEWAY_URL", "https://gw.example.com/webhook")
    monkeypatch.setenv("HUNTSTACK_GATEWAY_KEY", "k")
    if value is None:
        monkeypatch.delenv("HUNTSTACK_ALLOW_SUBMIT", raising=False)
    else:
        monkeypatch.setenv("HUNTSTACK_ALLOW_SUBMIT", value)
    assert worker_config.load_config().allow_submit is allowed


def test_submit_needs_all_three_guards():
    """Why: a job with dry_run false still runs dry unless the local switch and the adapter's channel allow submits."""
    claim = lambda dry: Claim(job=make_job("other", "https://x.example.com"), candidate=FAKE_CANDIDATE, dry_run=dry)
    cfg = lambda allow, channels=("generic",): types.SimpleNamespace(allow_submit=allow, submit_channels=frozenset(channels))
    assert dry_run_reason(claim(False), cfg(True)) == ""
    assert dry_run_reason(claim(False), cfg(False)) != ""
    assert dry_run_reason(claim(True), cfg(True)) != ""
    assert dry_run_reason(claim(False), cfg(True, ())) == "channel not enabled for submit"
    assert dry_run_reason(claim(False), cfg(True, ("karriere_at",))) == "channel not enabled for submit"


def test_submit_channel_is_the_adapter_chosen_by_host_not_the_label():
    """Why: a stale channel label must not enable submits for a different adapter."""
    job = make_job("karriere_at", "https://beispiel.jobs.personio.de/job/1/apply")
    cfg = types.SimpleNamespace(allow_submit=True, submit_channels=frozenset({"karriere_at"}))
    assert dry_run_reason(Claim(job=job, candidate=FAKE_CANDIDATE, dry_run=False), cfg) == "channel not enabled for submit"


@pytest.mark.parametrize("value,expected", [(None, frozenset()), ("", frozenset()),
                                            (" Karriere_at , personio,", frozenset({"karriere_at", "personio"}))])
def test_submit_channels_parse_from_env(monkeypatch, tmp_path, value, expected):
    """Why: the default is no channel; names are trimmed and lower-cased."""
    monkeypatch.setattr(worker_config, "WORKER_DIR", tmp_path)  # no real .env is read
    monkeypatch.setenv("HUNTSTACK_GATEWAY_URL", "https://gw.example.com/webhook")
    monkeypatch.setenv("HUNTSTACK_GATEWAY_KEY", "k")
    if value is None:
        monkeypatch.delenv("HUNTSTACK_SUBMIT_CHANNELS", raising=False)
    else:
        monkeypatch.setenv("HUNTSTACK_SUBMIT_CHANNELS", value)
    assert worker_config.load_config().submit_channels == expected


def test_deadline_raises_only_when_checked_after_expiry():
    """Why: the deadline is cooperative: nothing happens until our code checks it."""
    Deadline(60).check("fresh")
    with pytest.raises(JobTimeout, match="opening"):
        Deadline(0, started=0).check("opening")


@pytest.mark.parametrize("text,confirmed", [
    ("Vielen Dank", False), ("Vielen Dank für Ihr Interesse an unserem Unternehmen", False),
    ("Thank you for your interest", False), ("Vielen Dank für Ihre Bewerbung!", True),
    ("Ihre Bewerbung wurde erfolgreich übermittelt", True), ("Thank you for applying", True),
])
def test_confirmation_needs_an_application_phrase(text, confirmed):
    """Why: a bare thank-you on an ordinary page must not count as a sent application."""
    assert bool(CONFIRMED.search(text)) is confirmed


@pytest.fixture()
def page():
    """Why: a headless page where https://jobs.example.com redirects to LinkedIn, all served locally."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        p = browser.new_page()
        p.route(lambda u: u.startswith("http"), lambda r: r.fulfill(
            status=200, content_type="text/html",
            body="<title>Beispiel Firma GmbH Softwareentwickler</title><form><button type=submit>Senden</button></form>"))
        p.route("https://jobs.example.com/**", lambda r: r.fulfill(
            status=302, headers={"location": "https://www.linkedin.com/jobs/view/1"}))
        yield p
        browser.close()


def test_redirect_to_blocked_host_is_refused_after_goto(page):
    """Why: a harmless-looking apply URL that lands on LinkedIn is stopped before anything is filled (S6)."""
    with pytest.raises(PreSubmitError):
        open_page(types.SimpleNamespace(page=page, deadline=Deadline(60)), "https://jobs.example.com/apply")
    assert "linkedin.com" in page.url


def test_finish_application_refuses_blocked_host(page, tmp_path):
    """Why: the submit step checks page.url itself, whatever the adapter did before (S6)."""
    page.goto("https://www.linkedin.com/jobs/view/1")
    job = make_job("other", "https://jobs.example.com/apply")
    ctx = types.SimpleNamespace(page=page, job=job, dry_run=False, screenshot_dir=Path(tmp_path), journal=None,
                                deadline=Deadline(60))
    outcome = finish_application(ctx, page.get_by_role("button"))
    assert outcome.status == "needs_human" and "LinkedIn" in outcome.note


def test_dry_run_note_names_the_reason(tmp_path):
    """Why: the owner must see in the result note why a job was not submitted."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        p = browser.new_page()
        p.set_content("<h1>Softwareentwickler bei Beispiel Firma GmbH</h1><form><button type=submit>Senden</button></form>")
        ctx = types.SimpleNamespace(page=p, job=make_job("other", "https://jobs.example.com/apply"), dry_run=True,
                                    dry_run_reason="channel not enabled for submit", screenshot_dir=Path(tmp_path),
                                    journal=None, deadline=Deadline(60))
        outcome = finish_application(ctx, p.get_by_role("button"))
        browser.close()
    assert outcome.status == "filled_dry_run" and "channel not enabled for submit" in outcome.note
