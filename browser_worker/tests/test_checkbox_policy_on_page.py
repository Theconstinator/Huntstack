"""Why: checks the shared checkbox step on real DOM: labels are read from the box itself, a container with several
boxes is ambiguous, 'required' never comes from neighbouring text, long labels go to a human, and pre-ticked boxes
that are not deliberately ticked end unticked.

UPSTREAM: browser_worker.page_helpers.apply_checkbox_policy. DOWNSTREAM: pytest.
"""
import pytest
from playwright.sync_api import sync_playwright


from browser_worker.page_helpers import apply_checkbox_policy


@pytest.fixture(scope="module")
def page():
    """Why: one headless page reused for every DOM snippet."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        yield browser.new_page()
        browser.close()


def run(page, html):
    """Why: renders a snippet and applies the policy to the box with id 'b'; returns (problem, checked after)."""
    page.set_content(f"<html><body>{html}</body></html>")
    box = page.locator("#b")
    return apply_checkbox_policy(box), box.is_checked()


def test_required_privacy_box_is_ticked(page):
    """Why: the one box the worker ticks by itself."""
    assert run(page, '<label><input type=checkbox id=b required> Datenschutzerklärung gelesen</label>') == (None, True)


def test_container_with_two_boxes_is_ambiguous(page):
    """Why: text of a container holding another box may describe that other box."""
    problem, checked = run(page, '<div><input type=checkbox id=b><input type=checkbox> Datenschutz *</div>')
    assert problem and "other checkboxes" in problem and not checked


def test_required_marker_in_neighbouring_text_is_ignored(page):
    """Why: an asterisk of another field near the box must not make an unlabelled box 'required'."""
    html = '<div><span>Datenschutz</span><input type=checkbox id=b><span>Name *</span></div>'
    assert run(page, html) == (None, False)


def test_long_label_needs_human(page):
    """Why: a label of several hundred characters hides conditions a human must read."""
    problem, _ = run(page, f'<label><input type=checkbox id=b required> Datenschutz {"x " * 300}</label>')
    assert problem and "long text" in problem


def test_preticked_extra_consent_is_unticked(page):
    """Why: an optional consent to share data with group companies stays off even if the site pre-ticks it."""
    html = '<label><input type=checkbox id=b checked> Weitergabe an Konzerngesellschaften (Datenschutz)</label>'
    assert run(page, html) == (None, False)
