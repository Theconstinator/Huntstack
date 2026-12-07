"""Why: the shared validation-error scan finds a visible error message, retypes the affected field once, and the typed
entry satisfies a field whose JS validates on input plus blur while a bare fill() does not.

UPSTREAM: browser_worker.submit_flow (scan_validation_errors, retype_flagged_fields, validation_note), page_helpers (type_into), the karriere.at fixture.
DOWNSTREAM: pytest.
"""
import pytest
from playwright.sync_api import expect, sync_playwright

from browser_worker.page_helpers import type_into
from browser_worker.smoke_test_dry_run import FIXTURES, FIXTURE_FILES
from browser_worker.submit_flow import MAX_ERROR_NOTE_CHARS, NOTE_PREFIX, retype_flagged_fields, scan_validation_errors, validation_note

URL = "https://bewerben.karriere.at/job/1?emailerr=1"
EMAIL = "max.mustermann@example.com"


@pytest.fixture()
def page():
    """Why: a headless page showing the karriere.at fixture's contact form; no network."""
    html = (FIXTURES / FIXTURE_FILES["karriere"]).read_text(encoding="utf-8")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        p = browser.new_page()
        p.route(lambda u: u.startswith("http"), lambda r: r.fulfill(status=200, body=html, content_type="text/html; charset=utf-8"))
        p.goto(URL)
        p.get_by_role("button", name="Als Gast fortfahren").click()
        p.get_by_role("button", name="Daten lieber manuell eintragen").click()
        yield p
        browser.close()


def test_fill_leaves_the_email_error_but_typing_clears_it(page):
    """Why: reproduces the live bug: fill() never gives the field real key presses, typing does."""
    email = page.get_by_placeholder("E-Mail-Adresse", exact=True)
    email.fill(EMAIL)
    email.press("Tab")
    expect(page.locator("#emailerr")).to_be_visible()
    assert type_into(email, EMAIL)
    expect(page.locator("#emailerr")).to_be_hidden()


def test_scan_finds_the_message_and_the_retry_clears_it(page):
    """Why: the scan reports the visible error text; one retype of the flagged field resolves a validation that
    only needed real input events."""
    email = page.get_by_placeholder("E-Mail-Adresse", exact=True)
    email.fill(EMAIL)
    email.press("Tab")
    errors = scan_validation_errors(page)
    assert any("Bitte gib eine korrekte E-Mail-Adresse ein." in e for e in errors)
    retype_flagged_fields(page)
    assert scan_validation_errors(page) == []


def test_validation_note_is_capped():
    """Why: the owner-facing note stays short."""
    assert len(validation_note(["x" * 500])) <= len(NOTE_PREFIX) + MAX_ERROR_NOTE_CHARS
