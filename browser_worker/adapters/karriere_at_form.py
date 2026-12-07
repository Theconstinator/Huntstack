"""Why: applies through karriere.at's native "smart bewerben" form (bewerben.karriere.at), guest mode by default.

UPSTREAM: AdapterContext; form structure learned from a live read-only visit: "Als Gast fortfahren" button, a CV-import
          dialog ("Daten lieber manuell eintragen"), CV upload, Anrede/Vorname/Nachname/E-Mail/country code+phone,
          "Sonstige Dokumente" upload, two required Datenschutz checkboxes, button "Bewerbung abschließen", and an
          invisible reCAPTCHA. Optional Keychain login (service "huntstack-karriere", accounts "email" and "password").
DOWNSTREAM: adapters/__init__.py. The letter goes in as a PDF under "Sonstige Dokumente" (the notes box is limited to 3000 characters).

Never creates an account. The login path is untested against the live site (guest mode is used whenever offered).
"""
from __future__ import annotations

import re
import time

import keyring

from browser_worker.page_helpers import apply_checkbox_policy, open_page, page_text, settle, split_phone
from browser_worker.pre_submit_checks import compact
from browser_worker.submit_flow import finish_application
from browser_worker.worker_types import AdapterContext, Outcome

KEYCHAIN_SERVICE = "huntstack-karriere"
FORM_WAIT_SECONDS = 20


def _form_visible(page) -> bool:
    """Why: the empty contact form is showing once its "Vorname" field is visible."""
    field = page.get_by_placeholder("Vorname", exact=True)
    return field.count() > 0 and field.first.is_visible()


def _open_form(ctx: AdapterContext) -> Outcome | None:
    """Why: gets from the apply URL to the empty form (guest, or login from the Keychain); an Outcome means stop."""
    page = ctx.page
    logged_in_tried = False
    deadline = time.time() + FORM_WAIT_SECONDS
    while time.time() < deadline:
        ctx.deadline.check("opening the karriere.at form")
        manual = page.get_by_role("button", name="Daten lieber manuell eintragen")
        if manual.count() and manual.first.is_visible():
            manual.first.click()
            page.wait_for_timeout(800)
        if _form_visible(page) and not (manual.count() and manual.first.is_visible()):
            return None
        guest = page.get_by_role("button", name="Als Gast fortfahren")
        if guest.count() and guest.first.is_visible():
            guest.first.click()
        elif page.locator("input[type=password]").count() and not logged_in_tried:
            logged_in_tried = True
            problem = _log_in(page)
            if problem:
                return problem
        page.wait_for_timeout(700)
    return Outcome("needs_human", "karriere.at form not recognised: " + " ".join(page_text(page).split())[:150])


def _log_in(page) -> Outcome | None:
    """Why: only used when no guest option exists: signs in with the Keychain credentials, never creates an account."""
    email = keyring.get_password(KEYCHAIN_SERVICE, "email")
    password = keyring.get_password(KEYCHAIN_SERVICE, "password")
    if not email or not password:
        return Outcome("needs_human", "karriere.at needs a login and no Keychain entries exist "
                                      "(service huntstack-karriere, accounts email and password)")
    page.locator("input[type=email], input[name*=mail i], input[autocomplete=username]").first.fill(email)
    page.locator("input[type=password]").first.fill(password)
    page.get_by_role("button", name=re.compile(r"anmelden|einloggen|login", re.I)).first.click()
    settle(page)
    return None


def _select_country_code(page, code: str) -> bool:
    """Why: the phone field has a country picker defaulting to +43; other codes must be chosen from it."""
    trigger = page.locator("button[id*=popover-trigger]").first
    if trigger.inner_text().strip() == code:
        return True
    trigger.click()
    option = page.get_by_text(re.compile(rf"^\s*\{code}\s*$")).first
    if not option.count():
        return False
    option.click()
    return True


def run(ctx: AdapterContext) -> Outcome:
    """Why: the full karriere.at flow: open form, upload CV and letter, fill contact data, apply the shared checkbox
    rule (tick required privacy boxes, untick pre-ticked opt-ins), then submit through the shared flow."""
    page, c = ctx.page, ctx.candidate
    open_page(ctx, ctx.job.apply_url or ctx.job.url)
    problem = _open_form(ctx)
    if problem:
        return problem
    files = page.locator("input[type=file]")
    if files.count() != 2:
        return Outcome("needs_human", f"unexpected karriere.at form: {files.count()} upload fields instead of 2")
    files.nth(0).set_input_files(str(ctx.files.cv_path))
    if ctx.files.letter_path:
        files.nth(1).set_input_files(str(ctx.files.letter_path))
    for placeholder, value in (("Vorname", c.first_name), ("Nachname", c.last_name), ("E-Mail-Adresse", c.email)):
        page.get_by_placeholder(placeholder, exact=True).fill(value)
    code, national = split_phone(c.phone)
    if not national or not code or not _select_country_code(page, code):
        return Outcome("needs_human", "phone number missing or its country code could not be selected")
    page.get_by_placeholder("123456789", exact=True).fill(national)
    # Why: read back the CV upload (its file name carries the company slug) so a failed upload is caught before submit.
    wanted = compact(ctx.files.cv_path.stem)[:24]
    deadline = time.time() + 15
    while wanted not in compact(page_text(page)) and time.time() < deadline and not ctx.deadline.expired():
        page.wait_for_timeout(500)
    if wanted not in compact(page_text(page)):
        return Outcome("needs_human", "uploaded CV file name not shown on the page; upload not confirmed")
    for box in page.locator("input[type=checkbox]").all():
        problem = apply_checkbox_policy(box)
        if problem:
            return Outcome("needs_human", f"needs a human decision: {problem}")
    return finish_application(ctx, page.get_by_role("button", name="Bewerbung abschließen"))
