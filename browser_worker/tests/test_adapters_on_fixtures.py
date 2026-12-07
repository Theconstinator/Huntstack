"""Why: end-to-end behaviour of the adapters on offline form fixtures: dry run never submits, a real run submits only
when allowed and journals the click first, and captchas, wrong companies or titles, unknown required fields and
unclear checkboxes stop the job.

UPSTREAM: browser_worker.smoke_test_dry_run (fixture runner), tests/fixtures/*.html. DOWNSTREAM: pytest.
"""
from dataclasses import replace
from datetime import date

import pytest

from browser_worker import submit_flow
from browser_worker.smoke_test_dry_run import FAKE_CANDIDATE, run_fixture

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
    r = run_fixture("karriere", dry_run=True, query="?alert=1", probe="[c1.checked, c3.checked]")
    assert r.outcome.status == "filled_dry_run" and r.probe == [True, False]


def test_karriere_uploads_cv_and_letter_to_their_own_inputs():
    """Why: the real form re-renders the CV input after upload; the letter must still reach "Sonstige Dokumente"."""
    r = run_fixture("karriere", dry_run=True, probe="window.__files")
    assert r.outcome.status == "filled_dry_run" and "cover letter" not in r.outcome.note
    assert len(r.probe) == 2 and r.probe[0].startswith("Anschreiben_") and r.probe[1].startswith("CV_")


def test_karriere_multi_file_cv_input_takes_cv_and_letter_together():
    """Why: without a documents input, a multi-file CV input gets both PDFs in one upload."""
    r = run_fixture("karriere", dry_run=True, query="?docs=0", probe="window.__files")
    assert r.outcome.status == "filled_dry_run" and sorted(f.split("_")[0] for f in r.probe) == ["Anschreiben", "CV"]


def test_karriere_pastes_letter_into_notes_when_no_second_upload():
    """Why: a single-file CV input and no documents input leaves the notes textarea for the letter text."""
    r = run_fixture("karriere", dry_run=True, query="?docs=0&cvsingle=1", probe="[window.__files.length, notes.value]")
    assert r.outcome.status == "filled_dry_run" and r.probe[0] == 1 and "Beispiel Firma GmbH" in r.probe[1]


def test_karriere_without_any_letter_slot_proceeds_with_cv_only():
    """Why: no slot for the letter must not fail the job; the result note says so."""
    r = run_fixture("karriere", dry_run=True, query="?docs=0&cvsingle=1&notes=0", probe="window.__files.length")
    assert r.outcome.status == "filled_dry_run" and r.probe == 1 and "no cover-letter slot" in r.outcome.note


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


def test_personio_required_available_from_is_answered_with_today_without_a_profile_date():
    """Why: the owner is available from today, so a required start date gets today's date, never the notice period."""
    r = run_fixture("personio", dry_run=True, query="?turnstile=passed&avail_required=1",
                    probe="document.getElementById('field-available_from').value")
    assert r.outcome.status == "filled_dry_run" and r.probe == date.today().strftime("%d.%m.%Y")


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


def test_karriere_typed_email_clears_the_blur_validation():
    """Why: typing with key presses and a blur satisfies the form's own e-mail validation, so no error remains."""
    r = run_fixture("karriere", dry_run=True, query="?emailerr=1", probe="[emailerr.hidden, email.value]")
    assert r.outcome.status == "filled_dry_run" and "validation errors" not in r.outcome.note
    assert r.probe == [True, "max.mustermann@example.com"]


def test_karriere_persistent_email_error_needs_human_on_a_real_run():
    """Why: an error that survives the retry stops a real run before the submit click, with the error text."""
    r = run_fixture("karriere", dry_run=False, query="?emailerr=stuck")
    assert r.outcome.status == "needs_human" and "Bitte gib eine korrekte" in r.outcome.note
    assert len(r.outcome.note) <= 140 and not r.submitted and r.journal == []


def test_karriere_persistent_email_error_is_noted_in_dry_run():
    """Why: a dry run still reports filled_dry_run but shows the owner the remaining validation error in the note."""
    r = run_fixture("karriere", dry_run=True, query="?emailerr=stuck")
    assert r.outcome.status == "filled_dry_run" and "validation errors: " in r.outcome.note and not r.submitted


def test_karriere_two_step_dry_run_reaches_the_final_page_and_stops_before_submit():
    """Why: "Nächster Schritt" sends nothing, so dry run goes through it, ticks the consent box on the next page and
    stops right before the final submit."""
    r = run_fixture("karriere", dry_run=True, query="?steps=2", probe="[window.__step2shown === true, c1.checked]")
    assert r.outcome.status == "filled_dry_run" and not r.submitted and r.journal == []
    assert r.probe == [True, True]


def test_karriere_two_step_real_run_journals_only_the_final_click():
    """Why: the submit journal is written once, around the final click, not around the navigation step (S-guards)."""
    r = run_fixture("karriere", dry_run=False, query="?steps=2")
    assert r.outcome.status == "applied" and r.submitted and r.journal == CLICKED


def test_karriere_steps_that_never_reach_the_final_button_need_human():
    """Why: at most 3 navigation steps; if the final button never shows, a human takes over."""
    r = run_fixture("karriere", dry_run=False, query="?steps=loop")
    assert r.outcome.status == "needs_human" and "multi-step form not completed" in r.outcome.note
    assert not r.submitted and r.journal == []


STEP2_PROBE = "[startdate.value, salary.value, german.textContent.trim(), citizen.value, referral.value]"
NATIVE_GERMAN = "german.options[german.selectedIndex].text"


def test_karriere_step2_screening_questions_are_answered_from_the_profile():
    """Why: the employer's required questions on step 2 come from the Profile (start date today, optional referral left
    empty), so the dry run ends filled_dry_run with no empty-field note."""
    r = run_fixture("karriere", dry_run=True, query="?steps=2", probe=STEP2_PROBE)
    assert r.outcome.status == "filled_dry_run" and "required fields empty" not in r.outcome.note and not r.submitted
    assert r.probe == [date.today().strftime("%d.%m.%Y"), "55000", "Annähernd muttersprachlich - C2", "Österreich", ""]


def test_karriere_step2_real_run_with_answered_questions_applies():
    """Why: with every required question answered, the real run goes through and journals only the final click."""
    r = run_fixture("karriere", dry_run=False, query="?steps=2")
    assert r.outcome.status == "applied" and r.journal == CLICKED


def test_karriere_start_date_uses_available_from_and_the_date_input_format():
    """Why: contact_available_from wins over today, and a type=date input gets yyyy-mm-dd while a text input gets dd.mm.yyyy."""
    text = run_fixture("karriere", dry_run=True, query="?steps=2", probe="startdate.value",
                       candidate=replace(FAKE_CANDIDATE, available_from="2027-03-01"))
    dated = run_fixture("karriere", dry_run=True, query="?steps=2&datetype=1", probe="startdate.value")
    assert text.probe == "01.03.2027"
    assert dated.probe == date.today().isoformat()


def test_karriere_german_level_matches_the_option_text_case_insensitively():
    """Why: "muttersprache" from the Profile selects the option containing it, whatever the case."""
    r = run_fixture("karriere", dry_run=True, query="?steps=2", probe="german.textContent.trim()",
                    candidate=replace(FAKE_CANDIDATE, german_level="muttersprache"))
    assert r.probe == "Muttersprache"


def test_karriere_german_level_custom_listbox_is_selected_and_verified():
    """Why: the live German-level control is a custom listbox (no native select): the profile's list picks its first
    matching option, the trigger shows it afterwards, and no required field is reported empty."""
    r = run_fixture("karriere", dry_run=True, query="?steps=2", probe="german.textContent.trim()",
                    candidate=replace(FAKE_CANDIDATE, german_level="Muttersprache, C2, verhandlungssicher, fließend"))
    assert r.probe == "Muttersprache" and "required fields empty" not in r.outcome.note


def test_karriere_unmatched_german_level_leaves_the_placeholder_and_blocks_a_real_run():
    """Why: a custom dropdown still on "Auswählen..." counts as empty, so a real run stops before the journal."""
    r = run_fixture("karriere", dry_run=False, query="?steps=2", probe="german.textContent.trim()",
                    candidate=replace(FAKE_CANDIDATE, german_level="Klingonisch"))
    assert r.outcome.status == "needs_human" and "Deutschkenntnisse" in r.outcome.note
    assert r.probe == "Auswählen..." and not r.submitted and r.journal == []


def test_karriere_native_select_on_its_placeholder_counts_as_empty_and_is_answered():
    """Why: a native select whose first option is the "Auswählen..." placeholder is empty until answered."""
    r = run_fixture("karriere", dry_run=True, query="?steps=2&germanselect=1", probe=NATIVE_GERMAN)
    assert r.probe == "Annähernd muttersprachlich - C2"
    blocked = run_fixture("karriere", dry_run=False, query="?steps=2&germanselect=1", probe=NATIVE_GERMAN,
                          candidate=replace(FAKE_CANDIDATE, german_level="Klingonisch"))
    assert blocked.outcome.status == "needs_human" and "Deutschkenntnisse" in blocked.outcome.note
    assert blocked.probe == "Auswählen..." and not blocked.submitted


def test_karriere_numeric_salary_field_gets_digits_only():
    """Why: a type=number field cannot hold "EUR 55,000 gross per year"; it gets 55000, while a text field keeps the words."""
    profile = replace(FAKE_CANDIDATE, salary_expectation="EUR 55,000 gross per year, negotiable")
    number = run_fixture("karriere", dry_run=True, query="?steps=2&salarytype=number", probe="salary.value", candidate=profile)
    text = run_fixture("karriere", dry_run=True, query="?steps=2", probe="salary.value", candidate=profile)
    assert number.probe == "55000" and text.probe == "EUR 55,000 gross per year, negotiable"


@pytest.mark.parametrize("attr", ["pattern", "inputmode"])
def test_karriere_salary_field_numeric_by_pattern_or_inputmode_gets_digits_only(attr):
    """Why: pattern="\\d*" and inputmode=numeric mark a digits-only text field just like type=number does."""
    profile = replace(FAKE_CANDIDATE, salary_expectation="EUR 55,000 gross per year, negotiable")
    r = run_fixture("karriere", dry_run=True, query=f"?steps=2&salaryattr={attr}", probe="salary.value", candidate=profile)
    assert r.probe == "55000"


def test_karriere_missing_citizenship_is_listed_in_the_dry_run_note():
    """Why: no contact_citizenship means the question stays empty, and the dry run says which field is missing."""
    r = run_fixture("karriere", dry_run=True, query="?steps=2", candidate=replace(FAKE_CANDIDATE, citizenship=""))
    assert r.outcome.status == "filled_dry_run" and "required fields empty: Bitte gib hier deine Staatsbürgerschaft an." in r.outcome.note


def test_karriere_missing_citizenship_stops_a_real_run_before_the_journal():
    """Why: a real run never clicks submit over an empty required field, and writes no journal entry."""
    r = run_fixture("karriere", dry_run=False, query="?steps=2", candidate=replace(FAKE_CANDIDATE, citizenship=""))
    assert r.outcome.status == "needs_human" and r.outcome.note.startswith("required fields empty: ")
    assert len(r.outcome.note) <= len("required fields empty: ") + 120 and not r.submitted and r.journal == []


def test_karriere_unknown_required_question_needs_a_human_and_is_never_guessed():
    """Why: a required question no Profile key answers stays empty and blocks the real run."""
    r = run_fixture("karriere", dry_run=False, query="?steps=2&extraq=1", probe="extra.value")
    assert r.outcome.status == "needs_human" and "Welche Programmiersprache bevorzugst du?" in r.outcome.note
    assert r.probe == "" and not r.submitted and r.journal == []


def test_karriere_german_level_preference_list_tries_entries_in_order():
    """Why: "verhandlungssicher, B2, C2" tries the first entry first (no such option), then B2, which exists, so B2 is
    chosen over C2."""
    r = run_fixture("karriere", dry_run=True, query="?steps=2", probe="german.textContent.trim()",
                    candidate=replace(FAKE_CANDIDATE, german_level="verhandlungssicher, B2, C2"))
    assert r.probe == "Gut - B2"


def test_generic_unlabeled_radio_group_ticks_the_option_the_model_chose():
    """Why: radios without their own label are named by their value, so the model's "Austria" ticks the second radio,
    not the first one a group-name fallback would give."""
    r = run_fixture("other", dry_run=True, query="?radio=1", probe="[r_de.checked, r_at.checked]")
    assert r.outcome.status == "filled_dry_run" and r.probe == [False, True]
