"""Why: the one place that decides whether the Submit button is clicked, so the dry_run, host, company, title and
captcha rules and the submit journal cannot be bypassed by any adapter.

UPSTREAM: an AdapterContext whose form an adapter has already filled (ctx.dry_run already includes the local
          HUNTSTACK_ALLOW_SUBMIT and HUNTSTACK_SUBMIT_CHANNELS switches); pre_submit_checks.py, captcha_detection.py, screenshots.py, page_helpers.py,
          submit_journal.py.
DOWNSTREAM: every adapter in adapters/ ends by calling finish_application(); worker_main.py uses outcome_after_click().
"""
from __future__ import annotations

import logging
import re
import time

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from browser_worker.captcha_detection import detect_captchas
from browser_worker.page_helpers import page_text, settle
from browser_worker.pre_submit_checks import PreSubmitError, page_shows_company, page_shows_title, refuse_blocked_url
from browser_worker.screenshots import capture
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
FORM_ERRORS = re.compile(r"bitte\s+(gib|geben|w[äa]hl|f[üu]ll|lade)|pflichtfeld|ist\s+erforderlich|field\s+is\s+required|"
                         r"please\s+(enter|select|fill|provide)", re.I)
CONFIRM_WAIT_SECONDS = 20
CLICK_TIMEOUT_MS = 10000


def outcome_after_click(outcome: Outcome) -> Outcome:
    """Why: once the real click happened, only applied or submitted_unconfirmed may be reported (a retry as a fresh job
    could apply twice); anything else is folded into submitted_unconfirmed with the detail kept in the note."""
    if outcome.status in AFTER_CLICK_STATUSES:
        return outcome
    return Outcome("submitted_unconfirmed", f"submit was clicked, then {outcome.status}: {outcome.note}"[:500],
                   outcome.screenshot_b64)


def finish_application(ctx: AdapterContext, submit_button) -> Outcome:
    """Why: runs the final checks, screenshots the filled form, and clicks submit only when dry_run is false, the page
    is on an allowed host and shows the company and job title, and no unsolved captcha is showing."""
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
    report = detect_captchas(page)
    log.info("captcha: %s (dry_run=%s)", report.describe(), ctx.dry_run)
    pre = capture(page, ctx.screenshot_dir, job.id, "pre_submit")
    if ctx.dry_run:
        return Outcome("filled_dry_run", f"form filled, submit not clicked ({ctx.dry_run_reason}); captcha: {report.describe()}", pre)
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
