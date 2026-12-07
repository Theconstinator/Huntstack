"""Why: small browser helpers shared by all adapters (opening the page, cookie banner, page text, the checkbox rule,
phone numbers), so each adapter only holds what is specific to its form.

UPSTREAM: a Playwright page; pre_submit_checks.py (blocked hosts, checkbox_decision).
DOWNSTREAM: submit_flow.py and every adapter in adapters/.
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from browser_worker.pre_submit_checks import checkbox_decision, refuse_blocked_url

log = logging.getLogger("huntstack.worker")
TYPING_DELAY_MS = 15
COOKIE_REJECT = re.compile(r"^(alle\s+ablehnen|ablehnen|nur\s+(notwendige|erforderliche|essenzielle|essentielle)\b.*|"
                           r"reject(\s+all)?|decline(\s+all)?|deny(\s+all)?|necessary\s+only)$", re.I)


def dismiss_cookie_banner(page) -> None:
    """Why: declines non-essential cookies (never accepts) so the banner does not cover the form."""
    try:
        button = page.locator("#onetrust-reject-all-handler")
        if not button.count():
            button = page.get_by_role("button", name=COOKIE_REJECT)
        if button.count() and button.first.is_visible():
            button.first.click(timeout=3000)
            page.wait_for_timeout(500)
    except Exception:
        pass  # a banner we cannot dismiss is only a problem if it blocks the form, which later steps notice


def open_page(ctx, url: str) -> None:
    """Why: every adapter opens its form the same way: load, wait, refuse if it landed on a blocked host (redirects),
    decline cookies, and stop if the job's time is up."""
    page = ctx.page
    page.goto(url, wait_until="domcontentloaded")
    settle(page)
    refuse_blocked_url(page.url)
    dismiss_cookie_banner(page)
    ctx.deadline.check("page opened")


def type_into(field, value: str) -> bool:
    """Why: enters a value the way a person does (click, clear, key presses, Tab to blur) so the field's own JS
    validation sees input and blur events, which fill() alone does not trigger; falls back to fill() when the typed
    text did not stick, and returns whether the field now holds exactly the intended value."""
    field.click()
    field.fill("")
    field.press_sequentially(value, delay=TYPING_DELAY_MS)
    field.press("Tab")
    if field.input_value() == value:
        return True
    field.fill(value)
    field.press("Tab")
    return field.input_value() == value


def settle(page, timeout_ms: int = 8000) -> None:
    """Why: waits for the page to stop loading, but never fails if the page keeps polling (some ATS pages do)."""
    try:
        page.wait_for_load_state("networkidle", timeout=timeout_ms)
    except Exception:
        pass


def page_text(page) -> str:
    """Why: title plus visible body text, used for company and confirmation checks."""
    try:
        return f"{page.title()}\n{page.inner_text('body')}"
    except Exception:
        return ""


# Why: the box's own label (label element, aria-label, aria-labelledby); only if it has none, the text of the nearest
#      container that holds this one checkbox. A container with several checkboxes is ambiguous.
_CHECKBOX_LABEL_JS = """el => {
  const t = e => (e ? (e.innerText || e.textContent || '') : '').trim();
  const boxes = e => e.querySelectorAll('input[type=checkbox]').length;
  const lab = (el.labels && el.labels[0]) || el.closest('label');
  if (lab && boxes(lab) > 1) return {own: '', context: '', ambiguous: true};
  let own = lab ? t(lab) : '';
  if (!own) own = el.getAttribute('aria-label') || '';
  if (!own && el.getAttribute('aria-labelledby'))
    own = el.getAttribute('aria-labelledby').split(/\\s+/).map(id => t(document.getElementById(id))).join(' ');
  if (own.trim()) return {own, context: '', ambiguous: false};
  for (let up = el.parentElement, i = 0; up && i < 3; up = up.parentElement, i++) {
    if (boxes(up) > 1) return {own: '', context: '', ambiguous: true};
    if (t(up)) return {own: '', context: t(up), ambiguous: false};
  }
  return {own: '', context: '', ambiguous: false};
}"""
MAX_CHECKBOX_LABEL = 400
_REQUIRED_MARK = re.compile(r"\*|\((erforderlich|required)\)|pflichtfeld", re.I)


def squash(text) -> str:
    """Why: one line of text with runs of whitespace collapsed, for comparing and logging labels."""
    return " ".join(str(text).split())


def apply_checkbox_policy(box) -> Optional[str]:
    """Why: the one checkbox step every adapter uses: ticks only a required privacy consent, unticks every other
    pre-ticked box, and returns a problem text (needs_human) for required, ambiguous or very long labels."""
    info = box.evaluate(_CHECKBOX_LABEL_JS)
    own = squash(info["own"])
    label = own or squash(info["context"])
    if info["ambiguous"]:
        return "checkbox without its own label next to other checkboxes"
    if len(label) > MAX_CHECKBOX_LABEL:
        return f"checkbox with a long text a human must read: {label[:60]}"
    # Why: 'required' only from the box itself and its own label, never from text around it.
    required = bool(box.evaluate("e => e.required || e.getAttribute('aria-required') === 'true'")) \
        or bool(_REQUIRED_MARK.search(own))
    decision = checkbox_decision(label, required)
    if decision == "needs_human":
        return f"checkbox: {label[:60]}"
    if decision == "tick":
        box.check(force=True)
        log.info("checkbox ticked: %s", label[:60])
    elif box.is_checked():
        box.uncheck(force=True)
        log.info("checkbox unticked: %s", label[:60])
    else:
        log.info("checkbox left unticked: %s", label[:60])
    return None


KNOWN_COUNTRY_CODES = ("+421", "+420", "+386", "+385", "+43", "+49", "+41", "+39", "+36", "+44", "+48", "+33", "+34", "+31", "+1")


def split_phone(phone: str) -> tuple[str, str]:
    """Why: splits '+43 660 1234567' or '0660 1234567' into ('+43', '6601234567') for forms with a country picker."""
    p = re.sub(r"[^\d+]", "", phone)
    if p.startswith("00"):
        p = "+" + p[2:]
    if p.startswith("+"):
        for code in KNOWN_COUNTRY_CODES:
            if p.startswith(code):
                return code, p[len(code):].lstrip("0")
        return "", p
    return "+43", p.lstrip("0")
