"""Why: applies through karriere.at's native "smart bewerben" form (bewerben.karriere.at), guest mode by default.

UPSTREAM: AdapterContext; form structure learned from a live read-only visit: cookie banner, "Als Gast fortfahren"
          button, a CV-import dialog ("Daten lieber manuell eintragen"; it holds a third file input that disappears
          with the dialog), CV upload (single file), Anrede/Vorname/Nachname/E-Mail/country code+phone, "Sonstige
          Dokumente" upload (multiple files), "Anmerkungen" textarea (only after "Anmerkung hinzufügen"), one required
          karriere.at Datenschutz checkbox, button "Bewerbung abschließen" (or, in a two-step variant, "Nächster
          Schritt" first), and an invisible reCAPTCHA. Optional Keychain login (service "huntstack-karriere", accounts "email" and "password").
DOWNSTREAM: adapters/__init__.py. The letter goes in as a PDF under "Sonstige Dokumente"; if that slot is missing the
          adapter falls back to a multi-file CV input, then the notes textarea, then CV only (noted in the result).

Never creates an account. The login path is untested against the live site (guest mode is used whenever offered).
"""
from __future__ import annotations

import logging
import re
import time

import keyring

from browser_worker.page_helpers import apply_checkbox_policy, open_page, page_text, settle, split_phone, type_into
from browser_worker.pre_submit_checks import compact
from browser_worker.screening_questions import answer_screening_questions
from browser_worker.submit_flow import finish_application
from browser_worker.worker_types import AdapterContext, Outcome

log = logging.getLogger("huntstack.worker.karriere_at")
KEYCHAIN_SERVICE = "huntstack-karriere"
FORM_WAIT_SECONDS = 20
NOTES_MAX_CHARS = 3000
NO_LETTER_SLOT = "no cover-letter slot"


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


def _file_slots(page) -> list[dict]:
    """Why: describes the form's file inputs right now (index, multiple, label); the CV-import dropzone is skipped.
    Re-read before each upload, because the form re-renders inputs after an upload and indexes shift."""
    inputs = page.locator("input[type=file]")
    slots = []
    for i in range(inputs.count()):
        info = inputs.nth(i).evaluate("e => ({multiple: e.multiple, label: ((e.closest('label') || {}).innerText || '')})")
        if "reinziehen" in info["label"].lower():
            continue
        slots.append({"input": inputs.nth(i), "multiple": bool(info["multiple"]), "label": info["label"]})
    return slots


def _cv_slot(slots: list[dict]) -> dict | None:
    """Why: the CV input is the one labelled Lebenslauf; without that label, the first single-file input."""
    labelled = [s for s in slots if "lebenslauf" in s["label"].lower()]
    single = [s for s in slots if not s["multiple"]]
    return (labelled or single or slots or [None])[0]


def _notes_textarea(page):
    """Why: the "Anmerkungen" textarea only exists after "Anmerkung hinzufügen" is clicked; returns it or None.
    The hidden reCAPTCHA response textarea is never a candidate."""
    area = page.locator("textarea:not([name=g-recaptcha-response])")
    if not area.count():
        add = page.get_by_text("Anmerkung hinzufügen", exact=False)
        if add.count() and add.first.is_visible():
            add.first.click()
            page.wait_for_timeout(500)
    return area.first if area.count() and area.first.is_visible() else None


def _attach_letter(ctx: AdapterContext) -> tuple[str, bool]:
    """Why: puts the cover letter where this form variant has room for it, counting elements first so nothing waits
    for a slot that does not exist; returns (description, cv_done): description is "" when no letter is wanted, and cv_done is True when the CV was uploaded together with the letter."""
    page = ctx.page
    if not ctx.files.letter_path:
        return "", False
    slots = _file_slots(page)
    cv = _cv_slot(slots)
    others = [s for s in slots if s is not cv]
    if others:
        others[0]["input"].set_input_files(str(ctx.files.letter_path))
        return "letter uploaded as separate document", False
    if cv and cv["multiple"]:
        cv["input"].set_input_files([str(ctx.files.cv_path), str(ctx.files.letter_path)])
        return "cv+letter uploaded together", True
    text = ctx.job.cover_letter.strip()
    area = _notes_textarea(page)
    if area is not None and text and len(text) <= NOTES_MAX_CHARS:
        area.fill(text)
        return "letter pasted into notes", False
    return NO_LETTER_SLOT, False


def _apply_checkboxes(page) -> str | None:
    """Why: the shared checkbox rule on every checkbox of the current page or step; returns a problem text or None."""
    for box in page.locator("input[type=checkbox]").all():
        if box.evaluate("e => !!e.closest('[hidden]')"):
            continue  # a later step's box; it is handled once that step is showing
        problem = apply_checkbox_policy(box)
        if problem:
            return problem
    return None


def _answer_questions_and_tick_boxes(ctx: AdapterContext) -> str | None:
    """Why: what every page or step of the form needs: the employer's screening questions answered from the Profile
    (unknown ones stay empty for the required-field guard) and the shared checkbox rule; returns a problem text or None."""
    answer_screening_questions(ctx)
    return _apply_checkboxes(ctx.page)


def run(ctx: AdapterContext) -> Outcome:
    """Why: the full karriere.at flow: open form, upload CV and letter, fill contact data, apply the shared checkbox
    rule (tick required privacy boxes, untick pre-ticked opt-ins), then submit through the shared flow."""
    page, c = ctx.page, ctx.candidate
    open_page(ctx, ctx.job.apply_url or ctx.job.url)
    problem = _open_form(ctx)
    if problem:
        return problem
    # Why: letter first, because the CV upload re-renders the file inputs; slots are looked up fresh each time.
    log.info("karriere_at: form open, %d file input(s)", len(_file_slots(page)))
    letter, cv_done = _attach_letter(ctx)
    if letter:
        log.info("karriere_at: %s", letter)
    if not cv_done:
        slot = _cv_slot(_file_slots(page))
        if slot is None:
            return Outcome("needs_human", "karriere.at form has no CV upload field")
        slot["input"].set_input_files(str(ctx.files.cv_path))
        log.info("karriere_at: CV uploaded")
    for placeholder, value in (("Vorname", c.first_name), ("Nachname", c.last_name), ("E-Mail-Adresse", c.email)):
        # Why: typed (click, keys, Tab) so the form's own validation sees input and blur; fill() left a false
        #      "Bitte gib eine korrekte E-Mail-Adresse ein." under a correct address.
        if not type_into(page.get_by_placeholder(placeholder, exact=True), value):
            return Outcome("needs_human", f"karriere.at field {placeholder} does not hold the entered value")
        log.info("karriere_at: filled field %s", placeholder)
    code, national = split_phone(c.phone)
    if not national or not code or not _select_country_code(page, code):
        return Outcome("needs_human", "phone number missing or its country code could not be selected")
    type_into(page.get_by_placeholder("123456789", exact=True), national)
    log.info("karriere_at: filled fields phone country code, phone number")
    # Why: read back the CV upload (its file name carries the company slug) so a failed upload is caught before submit.
    wanted = compact(ctx.files.cv_path.stem)[:24]
    deadline = time.time() + 15
    while wanted not in compact(page_text(page)) and time.time() < deadline and not ctx.deadline.expired():
        page.wait_for_timeout(500)
    if wanted not in compact(page_text(page)):
        return Outcome("needs_human", "uploaded CV file name not shown on the page; upload not confirmed")
    problem = _answer_questions_and_tick_boxes(ctx)
    if problem:
        return Outcome("needs_human", f"needs a human decision: {problem}")
    # Why: a form variant has "Nächster Schritt" first; its checkbox and final button sit on the next page.
    outcome = finish_application(ctx, page.get_by_role("button", name="Bewerbung abschließen"),
                                 on_step=lambda: _answer_questions_and_tick_boxes(ctx))
    if letter == NO_LETTER_SLOT:
        outcome.note += f"; {NO_LETTER_SLOT}, applied with CV only"
    return outcome
