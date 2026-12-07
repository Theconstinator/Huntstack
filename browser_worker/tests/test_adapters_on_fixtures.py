"""Why: end-to-end behaviour of the adapters on offline form fixtures: dry run never submits, a real run submits only
when allowed and journals the click first, and captchas, wrong companies or titles, unknown required fields and
unclear checkboxes stop the job.

UPSTREAM: browser_worker.smoke_test_dry_run (fixture runner), tests/fixtures/*.html. DOWNSTREAM: pytest.
"""
import pytest

from browser_worker import submit_flow
from browser_worker.smoke_test_dry_run import run_fixture

CLICKED = [("smoke-1", "clicking")]


@pytest.mark.parametrize("channel", ["karriere", "personio", "other"])
def test_dry_run_fills_but_never_submits(channel):
    """Why: dry run must fill and screenshot but never click, and never write the submit journal."""
    r = run_fixture(channel, dry_run=True)
    assert r.outcome.status == "filled_dry_run" and not r.submitted and r.outcome.screenshot_b64
    assert r.journal == []


def test_karriere_real_run_submits_with_invisible_captcha():
    """Why: the happy path on karriere.at, with the click journaled."""
    r = run_fixture("karriere", dry_run=False)
    assert r.outcome.status == "applied" and r.submitted and r.journal == CLICKED


def test_karriere_unticks_preticked_job_alert():
    """Why: the karriere.at adapter uses the shared checkbox rule, so a pre-ticked opt-in ends unticked (S4)."""
    r = run_fixture("karriere", dry_run=True, probe="[c1.checked, c2.checked, c3.checked]")
    assert r.outcome.status == "filled_dry_run" and r.probe == [True, True, False]


def test_personio_unsolved_turnstile_gives_needs_captcha():
    """Why: an unsolved visible captcha stops the job before any click."""
    r = run_fixture("personio", dry_run=False)
    assert r.outcome.status == "needs_captcha" and not r.submitted and r.journal == []


def test_personio_passed_turnstile_submits():
    """Why: a captcha that already passed lets the real run submit."""
    r = run_fixture("personio", dry_run=False, query="?turnstile=passed")
    assert r.outcome.status == "applied" and r.submitted and r.journal == CLICKED


def test_personio_never_types_notice_period_into_available_from():
    """Why: "1 Monat" is not a start date; an optional available_from stays empty."""
    r = run_fixture("personio", dry_run=True, probe="document.getElementById('field-available_from').value")
    assert r.outcome.status == "filled_dry_run" and r.probe == ""


def test_personio_required_available_from_needs_human():
    """Why: a required start date the worker cannot know goes to a human."""
    r = run_fixture("personio", dry_run=False, query="?turnstile=passed&avail_required=1")
    assert r.outcome.status == "needs_human" and "Verfügbar" in r.outcome.note and not r.submitted


def test_personio_submit_is_scoped_to_the_application_form():
    """Why: a newsletter form's submit button earlier on the page is never clicked (S5)."""
    r = run_fixture("personio", dry_run=False, query="?turnstile=passed&newsletter=1", probe="window.__newsletter === true")
    assert r.outcome.status == "applied" and r.probe is False


def test_generic_real_run_submits():
    """Why: the generic happy path, with the click journaled."""
    r = run_fixture("other", dry_run=False)
    assert r.outcome.status == "applied" and r.submitted and r.journal == CLICKED


def test_generic_unknown_required_field_needs_human():
    """Why: a required question no candidate key answers goes to a human."""
    r = run_fixture("other", dry_run=False, query="?extra=1")
    assert r.outcome.status == "needs_human" and "forklift" in r.outcome.note and not r.submitted


def test_generic_unticks_preticked_box_of_unknown_purpose():
    """Why: every pre-ticked box the worker does not deliberately tick ends unticked (S3)."""
    r = run_fixture("other", dry_run=True, query="?pretick=1", probe="[age.checked, nl.checked, pp.checked]")
    assert r.outcome.status == "filled_dry_run" and r.probe == [False, False, True]


def test_generic_page_without_job_title_needs_human():
    """Why: a careers page that does not show the job title is not the job's form (S7)."""
    r = run_fixture("other", dry_run=False, query="?careers=1")
    assert r.outcome.status == "needs_human" and "title" in r.outcome.note and not r.submitted


def test_generic_never_clicks_a_submit_button_as_apply_entry():
    """Why: looking for the "Bewerben" entry must not submit some other form."""
    r = run_fixture("other", dry_run=False, query="?entry=1")
    assert r.outcome.status == "needs_human" and not r.submitted


def test_validation_error_after_click_is_submitted_unconfirmed():
    """Why: after the real click only applied or submitted_unconfirmed may be reported (S1)."""
    r = run_fixture("other", dry_run=False, query="?reject=1")
    assert r.outcome.status == "submitted_unconfirmed" and "validation" in r.outcome.note and r.journal == CLICKED


def test_disabled_submit_fails_on_the_trial_click_without_journal(monkeypatch):
    """Why: the trial click catches an unclickable button before anything is journaled or clicked."""
    monkeypatch.setattr(submit_flow, "CLICK_TIMEOUT_MS", 1000)
    r = run_fixture("other", dry_run=False, query="?disabled=1")
    assert r.outcome.status == "failed" and not r.submitted and r.journal == []


def test_wrong_company_on_page_is_not_submitted():
    """Why: a form of another employer is never submitted."""
    r = run_fixture("personio", dry_run=False, query="?turnstile=passed", company="Ganz Andere Firma GmbH")
    assert r.outcome.status == "needs_human" and not r.submitted
