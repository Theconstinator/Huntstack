"""Why: checks that captcha widgets are recognised and their solved state read correctly from local HTML, without
network (all http requests are stubbed) and without ever interacting with a widget.

UPSTREAM: browser_worker.captcha_detection. DOWNSTREAM: pytest.
"""
import pytest
from playwright.sync_api import sync_playwright

from browser_worker.captcha_detection import classify_snapshot, detect_captchas

PAGES = {
    "none": ("<form><input name=a></form>", {}),
    "recaptcha_invisible": ('<iframe src="https://www.google.com/recaptcha/api2/anchor?size=invisible" width=256 height=60></iframe>'
                            '<textarea name="g-recaptcha-response" style="display:none"></textarea>', {"recaptcha": "invisible"}),
    "recaptcha_visible_unsolved": ('<iframe src="https://www.google.com/recaptcha/api2/anchor?size=normal" width=304 height=78></iframe>'
                                   '<textarea name="g-recaptcha-response"></textarea>', {"recaptcha": "unsolved"}),
    "recaptcha_solved": ('<iframe src="https://www.google.com/recaptcha/api2/anchor?size=normal" width=304 height=78></iframe>'
                         '<textarea name="g-recaptcha-response">tok</textarea>', {"recaptcha": "solved"}),
    "recaptcha_v3_script_only": ('<script src="https://www.google.com/recaptcha/api.js?render=KEY"></script>', {"recaptcha": "invisible"}),
    "turnstile_unsolved": ('<iframe src="https://challenges.cloudflare.com/cdn-cgi/x" width=300 height=65></iframe>'
                           '<input type=hidden name="cf-turnstile-response" value="">', {"turnstile": "unsolved"}),
    "turnstile_solved": ('<iframe src="https://challenges.cloudflare.com/cdn-cgi/x" width=300 height=65></iframe>'
                         '<input type=hidden name="cf-turnstile-response" value="0.abc">', {"turnstile": "solved"}),
    "hcaptcha_visible": ('<iframe src="https://newassets.hcaptcha.com/captcha/v1/x" width=300 height=75></iframe>', {"hcaptcha": "unsolved"}),
    "friendly_unfinished": ('<div class="frc-captcha" style="width:300px;height:60px"></div>'
                            '<input type=hidden name="frc-captcha-solution" value=".UNFINISHED">', {"friendlycaptcha": "unsolved"}),
    "friendly_solved": ('<div class="frc-captcha" style="width:300px;height:60px"></div>'
                        '<input type=hidden name="frc-captcha-solution" value="abc.def">', {"friendlycaptcha": "solved"}),
}


@pytest.fixture(scope="module")
def page():
    """Why: one headless page with every http request stubbed, reused for all snippets."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        p = browser.new_page()
        p.route(lambda u: u.startswith("http"), lambda r: r.fulfill(status=200, body="", content_type="text/html"))
        yield p
        browser.close()


@pytest.mark.parametrize("name", PAGES)
def test_detects_widget_and_state(page, name):
    """Why: each widget kind and state is read correctly from the DOM."""
    html, expected = PAGES[name]
    page.set_content(f"<html><body>{html}</body></html>")
    report = detect_captchas(page)
    assert {w.kind: w.state for w in report.widgets} == expected
    assert report.blocking == ("unsolved" in expected.values())


def test_classify_snapshot_is_pure():
    """Why: the classifier works on plain data, without a browser."""
    snap = {"frames": [], "scripts": [], "containers": [], "tokens": []}
    assert classify_snapshot(snap).widgets == []
