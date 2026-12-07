"""Why: the one place that decides whether the Submit button is clicked, so the dry_run, host, company, title and
captcha rules and the submit journal cannot be bypassed by any adapter.

UPSTREAM: an AdapterContext whose form an adapter has already filled (ctx.dry_run already includes the local
          HUNTSTACK_ALLOW_SUBMIT and HUNTSTACK_SUBMIT_CHANNELS switches); pre_submit_checks.py, captcha_detection.py, screenshots.py, page_helpers.py,
          submit_journal.py.
DOWNSTREAM: every adapter in adapters/ ends by calling finish_application(); worker_main.py uses outcome_after_click().

Before the final click (and before reporting filled_dry_run) it also steps through "Nächster Schritt"/"Weiter"/"Next"
navigation buttons (never a submit; allowed in dry run because they send nothing), scans for visible validation
errors, and refuses to go on while a visible required field is still empty.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Callable, Optional

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from browser_worker.captcha_detection import detect_captchas
from browser_worker.page_helpers import page_text, settle, type_into
from browser_worker.pre_submit_checks import PreSubmitError, page_shows_company, page_shows_title, refuse_blocked_url
from browser_worker.screenshots import capture
from browser_worker.screening_questions import empty_required_fields
from browser_worker.submit_journal import AFTER_CLICK_STATUSES
from browser_worker.worker_types import AdapterContext, Outcome

log = logging.getLogger("huntstack.worker")
# Why: only phrases that are specific to a sent application count; a bare "Vielen Dank" or "thank you for your
#      interest" also appears on ordinary job pages.
CONFIRMED = re.compile(
    r"(vielen\s+)?dank(e)?\s+f(ü|ue)r\s+(deine|ihre|dein|ihr)\s+bewerbung"
    r"|bewerbung\s+(wurde\s+)?(erfolgreich\s+)?(versendet|gesendet|abgeschickt|[üu]bermittelt|eingegangen|erhalten)"
    r"|erfolgreich\s+(beworben|versendet|gesendet|[üu]bermittelt|abgeschickt)"
    r"|thank\s+you\s+for\s+(your\s+)?appl|application\s+(has\s+been\s+)?(received|submitted|sent)"
    r"|we(\s+have|'ve)\s+received\s+your\s+application", re.I)
FORM_ERRORS = re.compile(r"bitte\s+(gib|geben|w[äa]hl|f[üu]ll\w*\s+(dieses|das)\b|lade)|pflichtfeld|ist\s+erforderlich|field\s+is\s+required|"
                         r"please\s+(enter|select|fill|provide)|ung(ü|ue)ltig|\binvalid\b", re.I)
# Why: a navigation button inside the apply flow (not the final submit); the only thing clicked before the final step.
NEXT_STEP = re.compile(r"^\s*(n[äa]chster\s+schritt|weiter|next(\s+step)?|continue|fortfahren)\s*$", re.I)
MAX_STEPS = 3
MAX_ERROR_NOTE_CHARS = 120
NOTE_PREFIX = "validation errors: "
EMPTY_PREFIX = "required fields empty: "
StepHook = Optional[Callable[[], Optional[str]]]  # re-runs an adapter's per-page work after a step; returns a problem text
_TEXT_FIELD = "input:not([type=checkbox]):not([type=radio]):not([type=file]),textarea"
# Why: visible validation errors = aria-invalid inputs, visible small elements whose class says error/invalid, or small
#      leaf elements with a typical message; labels and legends are skipped ("* Pflichtfeld" legends are not errors).
#      Inputs next to such an error are tagged data-hs-retry so they can be retyped once.
_VALIDATION_JS = """([pattern, textField]) => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const txt = e => (e.innerText || '').trim().replace(/\\s+/g, ' ');
  const msg = new RegExp(pattern, 'i');
  const skipTag = /^(LABEL|LEGEND|OPTION|SCRIPT|STYLE|HTML|BODY|FORM|NOSCRIPT)$/;
  const found = []; const bad = new Set();
  document.querySelectorAll('[data-hs-retry]').forEach(e => e.removeAttribute('data-hs-retry'));
  for (const e of document.querySelectorAll('input[aria-invalid=true],textarea[aria-invalid=true],select[aria-invalid=true]')) {
    if (!vis(e)) continue;
    if (e.matches(textField)) bad.add(e);
    found.push('invalid field: ' + (e.getAttribute('placeholder') || e.name || e.id || e.type));
  }
  for (const e of document.querySelectorAll('body *')) {
    if (skipTag.test(e.tagName) || !vis(e)) continue;
    const t = txt(e);
    if (!t || t.length > 160 || [...e.children].some(c => vis(c) && txt(c) === t)) continue;
    const cls = typeof e.className === 'string' ? e.className : '';
    if (/error|invalid/i.test(cls) || (!e.children.length && msg.test(t))) {
      found.push(t);
      for (let up = e.parentElement, i = 0; up && i < 2; up = up.parentElement, i++)
        up.querySelectorAll(textField).forEach(f => { if (vis(f)) bad.add(f); });
    }
  }
  bad.forEach(f => f.setAttribute('data-hs-retry', '1'));
  return [...new Set(found)];
}"""
CONFIRM_WAIT_SECONDS = 20
CLICK_TIMEOUT_MS = 10000


def outcome_after_click(outcome: Outcome) -> Outcome:
    """Why: once the real click happened, only applied or submitted_unconfirmed may be reported (a retry as a fresh job
    could apply twice); anything else is folded into submitted_unconfirmed with the detail kept in the note."""
    if outcome.status in AFTER_CLICK_STATUSES:
        return outcome
    return Outcome("submitted_unconfirmed", f"submit was clicked, then {outcome.status}: {outcome.note}"[:500],
                   outcome.screenshot_b64)


def scan_validation_errors(page) -> list[str]:
    """Why: lists the visible validation errors on the page (and tags the text fields next to them data-hs-retry)."""
    return page.evaluate(_VALIDATION_JS, [FORM_ERRORS.pattern, _TEXT_FIELD])


def retype_flagged_fields(page) -> None:
    """Why: gives a field whose own JS never saw input/blur events one more chance, by typing its value again."""
    for field in page.locator("[data-hs-retry]").all():
        value = field.input_value()
        if value:
            type_into(field, value)


def validation_note(errors: list[str], prefix: str = NOTE_PREFIX) -> str:
    """Why: the owner-facing text for remaining validation errors (or, with EMPTY_PREFIX, empty required fields),
    the listed text capped at MAX_ERROR_NOTE_CHARS."""
    return (prefix + "; ".join(errors))[: len(prefix) + MAX_ERROR_NOTE_CHARS]


def _step_button(page):
    """Why: the visible navigation button of a multi-step form, or None."""
    for button in page.get_by_role("button", name=NEXT_STEP).all():
        if button.is_visible():
            return button
    return None


def advance_steps(ctx: AdapterContext, submit_button, on_step: StepHook) -> Optional[Outcome]:
    """Why: clicks "Nächster Schritt"/"Weiter"/"Next" (max MAX_STEPS times) until the final submit button shows; these
    clicks send nothing, so they also run in dry run. on_step re-runs the adapter's per-page work (checkboxes) and
    returns a problem text or None. An Outcome means stop."""
    page = ctx.page
    for _ in range(MAX_STEPS):
        if submit_button.count() and submit_button.first.is_visible():
            return None
        button = _step_button(page)
        if button is None:
            break
        try:
            button.click(trial=True, timeout=CLICK_TIMEOUT_MS)
            button.click(timeout=CLICK_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            return Outcome("needs_human", "next-step button not clickable",
                           capture(page, ctx.screenshot_dir, ctx.job.id, "step_blocked"))
        settle(page, 4000)
        page.wait_for_timeout(500)
        try:
            refuse_blocked_url(page.url)
        except PreSubmitError as e:
            return Outcome("needs_human", str(e))
        ctx.deadline.check("next step")
        problem = on_step() if on_step else None
        if problem:
            return Outcome("needs_human", f"needs a human decision: {problem}")
    if submit_button.count() == 0:
        return Outcome("needs_human", "multi-step form not completed",
                       capture(page, ctx.screenshot_dir, ctx.job.id, "steps_incomplete"))
    return None


def finish_application(ctx: AdapterContext, submit_button, on_step: StepHook = None) -> Outcome:
    """Why: runs the final checks, screenshots the filled form, and clicks submit only when dry_run is false, the page
    is on an allowed host and shows the company and job title, no validation error remains and no unsolved captcha is
    showing; navigation steps of a multi-step form are completed first (the journal covers only the final click)."""
    page, job = ctx.page, ctx.job
    try:
        refuse_blocked_url(page.url)
    except PreSubmitError as e:
        return Outcome("needs_human", str(e))
    text = page_text(page)
    if not page_shows_company(text, job.company):
        return Outcome("needs_human", "form page does not show the target company name; not submitting",
                       capture(page, ctx.screenshot_dir, job.id, "company_mismatch"))
    if not page_shows_title(text, job.title):
        return Outcome("needs_human", "form page does not show the job title (generic or open application?); not submitting",
                       capture(page, ctx.screenshot_dir, job.id, "title_mismatch"))
    stopped = advance_steps(ctx, submit_button, on_step)
    if stopped:
        return stopped
    errors = scan_validation_errors(page)
    if errors:
        retype_flagged_fields(page)
        errors = scan_validation_errors(page)
    # Why: validation errors only show after a submit click, so required fields left empty are found by looking at them.
    empty = empty_required_fields(page)
    report = detect_captchas(page)
    log.info("captcha: %s (dry_run=%s); validation errors: %s; empty required fields: %s", report.describe(), ctx.dry_run, errors, empty)
    pre = capture(page, ctx.screenshot_dir, job.id, "pre_submit")
    if ctx.dry_run:
        notes = ([validation_note(errors)] if errors else []) + ([validation_note(empty, EMPTY_PREFIX)] if empty else [])
        extra = "".join(f"; {n}" for n in notes)
        return Outcome("filled_dry_run", f"form filled, submit not clicked ({ctx.dry_run_reason}); captcha: {report.describe()}{extra}", pre)
    if errors:
        return Outcome("needs_human", validation_note(errors), pre)
    if empty:
        return Outcome("needs_human", validation_note(empty, EMPTY_PREFIX), pre)
    if report.blocking:
        return Outcome("needs_captcha", f"visible captcha not passed ({report.describe()}); not submitting", pre)

    base_confirmed = len(CONFIRMED.findall(text))
    base_errors = len(FORM_ERRORS.findall(text))
    base_invalid = page.locator("[aria-invalid='true']").count()
    before_url = page.url
    try:
        submit_button.click(trial=True, timeout=CLICK_TIMEOUT_MS)  # actionability only; nothing is clicked
    except PlaywrightTimeoutError:
        status = "needs_captcha" if any(w.state != "solved" for w in report.widgets) else "failed"
        return Outcome(status, f"submit button not clickable (disabled?); captcha: {report.describe()}",
                       capture(page, ctx.screenshot_dir, job.id, "not_clickable"))
    ctx.deadline.check("before submit")
    # Why: journaled (and fsynced) before the click, so a crash from here on can never lead to a second application.
    ctx.journal.record_clicking(job.id, job.apply_url or job.url)
    try:
        submit_button.click(timeout=CLICK_TIMEOUT_MS)
    except Exception as e:
        return Outcome("submitted_unconfirmed", f"submit click raised {type(e).__name__} after the trial click passed; "
                       "may or may not be sent, check the mailbox", capture(page, ctx.screenshot_dir, job.id, "post_submit"))
    deadline = time.time() + CONFIRM_WAIT_SECONDS
    while time.time() < deadline:
        page.wait_for_timeout(1000)
        text = page_text(page)
        if len(CONFIRMED.findall(text)) > base_confirmed or (page.url != before_url and CONFIRMED.search(text)):
            settle(page, 3000)
            return Outcome("applied", "confirmation text shown after submit", capture(page, ctx.screenshot_dir, job.id, "post_submit"))
        if detect_captchas(page).blocking:
            return Outcome("submitted_unconfirmed", "submit clicked, then a visible captcha challenge appeared; "
                           "probably not sent, check by hand", capture(page, ctx.screenshot_dir, job.id, "post_submit"))
        if len(FORM_ERRORS.findall(text)) > base_errors or page.locator("[aria-invalid='true']").count() > base_invalid:
            return Outcome("submitted_unconfirmed", "submit clicked, then the form showed validation errors; "
                           "probably not sent, check by hand", capture(page, ctx.screenshot_dir, job.id, "post_submit"))
    return Outcome("submitted_unconfirmed", "submit clicked but no confirmation text was detected; check the mailbox",
                   capture(page, ctx.screenshot_dir, job.id, "post_submit"))
