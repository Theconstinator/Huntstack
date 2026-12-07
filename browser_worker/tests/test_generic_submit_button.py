"""Why: checks that the generic filler picks the submit button of the form it filled, and still refuses to guess
when that form itself is ambiguous or no form holds the fields.

UPSTREAM: browser_worker.adapters.generic_form_filler (scan_fields via screening_questions, _find_submit). DOWNSTREAM: pytest.
"""
import pytest
from playwright.sync_api import sync_playwright

from browser_worker.adapters.generic_form_filler import _find_submit
from browser_worker.screening_questions import scan_fields

APPLY_FORM = "<form id=apply><label>Email <input name=email></label><button type=submit>Bewerbung absenden</button>{extra}</form>"
SEARCH_FORM = "<form id=search><button type=submit>Senden</button></form>"


@pytest.fixture(scope="module")
def page():
    """Why: one headless page reused for every layout; no network."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        yield browser.new_page()
        browser.close()


def submit_for(page, html):
    """Why: loads the layout, tags the fields like the adapter does, and returns the chosen button's form id."""
    page.set_content(html)
    scan_fields(page)
    button = _find_submit(page)
    return None if button is None else button.evaluate("b => b.form ? b.form.id : ''")


def test_button_in_the_filled_form_wins_over_one_elsewhere(page):
    """Why: a search or newsletter "Senden" elsewhere on the page must not make the submit ambiguous."""
    assert submit_for(page, SEARCH_FORM + APPLY_FORM.format(extra="")) == "apply"


def test_two_submit_buttons_in_the_filled_form_stay_ambiguous(page):
    """Why: inside the form the old rule still holds: more than one match goes to a human."""
    assert submit_for(page, APPLY_FORM.format(extra="<button type=submit>Senden</button>")) is None


def test_fields_without_a_form_fall_back_to_the_whole_page(page):
    """Why: forms built from plain divs keep the page-wide rule (exactly one match, else a human)."""
    fields = "<label>Email <input name=email></label>"
    assert submit_for(page, fields + "<button>Absenden</button>") == ""
    assert submit_for(page, fields + "<button>Absenden</button><button>Senden</button>") is None
