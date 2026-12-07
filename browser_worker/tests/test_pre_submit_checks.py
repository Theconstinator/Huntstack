"""Why: locks down the safety rules (blocked channels, CV file naming, company check, checkbox policy, temp-file cleanup).

UPSTREAM: browser_worker.pre_submit_checks. DOWNSTREAM: pytest (run from the repo root).
"""
import base64
from pathlib import Path

import pytest

from browser_worker.pre_submit_checks import (PreSubmitError, check_cover_letter, checkbox_decision, letter_names_company,
                                              company_file_slug, file_name_has_company, normalize_company,
                                              page_shows_company, page_shows_title, prepared_job_files,
                                              refuse_blocked_channel, refuse_blocked_url)
from browser_worker.smoke_test_dry_run import make_job


def test_slug_and_normalize_match_the_javascript_versions():
    """Why: the Python ports must agree with n8n's JavaScript."""
    assert company_file_slug("Müller & Söhne GmbH") == "Muller_Sohne_GmbH"
    assert normalize_company("Foo GmbH") == normalize_company("FOO AG") == "foo"
    assert normalize_company("Foo & Co. KG") == "foo"


@pytest.mark.parametrize("channel,url", [("linkedin", "https://x.example.com"), ("StepStone", ""),
                                         ("other", "https://www.linkedin.com/jobs/view/1"),
                                         ("other", "https://www.stepstone.at/job/1")])
def test_blocked_channels_are_refused(channel, url):
    """Why: LinkedIn and StepStone are refused by label or by either URL."""
    with pytest.raises(PreSubmitError):
        refuse_blocked_channel(make_job(channel, url))


def test_normal_channel_passes():
    """Why: ordinary ATS hosts are not refused."""
    refuse_blocked_channel(make_job("personio", "https://x.jobs.personio.de/job/1/apply"))


def test_company_must_be_on_the_page():
    """Why: the form must belong to the target employer."""
    assert page_shows_company("Bewerbung bei Beispiel Firma GmbH", "Beispiel Firma GmbH")
    assert page_shows_company("Welcome to BEISPIEL FIRMA AG careers", "Beispiel Firma GmbH")
    assert not page_shows_company("Bewerbung bei Andere Firma GmbH", "Beispiel Firma GmbH")
    assert not page_shows_company("anything", "")


def test_cv_written_to_fresh_temp_dir_and_deleted():
    """Why: each job gets its own temp dir, deleted afterwards."""
    job = make_job("other", "https://x.example.com")
    with prepared_job_files(job) as a:
        assert a.cv_path.read_bytes().startswith(b"%PDF")
        first = a.directory
        with prepared_job_files(job) as b:
            assert b.directory != first
    assert not first.exists()


def test_cv_dir_deleted_even_when_the_job_crashes():
    """Why: a crash must not leave the CV on disk."""
    job = make_job("other", "https://x.example.com")
    with pytest.raises(RuntimeError):
        with prepared_job_files(job) as files:
            kept = files.directory
            raise RuntimeError("boom")
    assert not Path(kept).exists()


def test_cv_file_name_without_company_is_refused():
    """Why: a CV named for another company is never uploaded."""
    job = make_job("other", "https://x.example.com")
    bad = job.__class__(**{**job.__dict__, "cv_file_name": "CV_Other_Company.pdf"})
    with pytest.raises(PreSubmitError):
        with prepared_job_files(bad):
            pass


def test_non_pdf_payload_is_refused():
    """Why: only a real PDF is uploaded."""
    job = make_job("other", "https://x.example.com")
    bad = job.__class__(**{**job.__dict__, "cv_pdf_base64": base64.b64encode(b"not a pdf").decode()})
    with pytest.raises(PreSubmitError):
        with prepared_job_files(bad):
            pass


@pytest.mark.parametrize("label,required,expected", [
    ("karriere.at Datenschutzerklärung *", True, "tick"),
    ("Ich stimme der Verarbeitung meiner personenbezogenen Daten für diese Bewerbung zu", True, "tick"),
    ("I agree to the processing of my personal data", True, "tick"),
    ("Ich möchte Job-Alerts per E-Mail erhalten", False, "leave"),
    ("Newsletter abonnieren", False, "leave"),
    ("Aufnahme in den Talentpool für weitere Stellen", False, "leave"),
    ("Aufnahme in den Talentpool, Datenschutz", True, "needs_human"),
    ("Ich bin über 18 Jahre alt", True, "needs_human"),
    ("Datenschutzerklärung gelesen", False, "leave"),
    ("Aufnahme in die Talentdatenbank", False, "leave"),
    ("Aufnahme in den Bewerberpool", True, "needs_human"),
    ("Kandidatenpool der Gruppe", False, "leave"),
    ("Ich akzeptiere die AGB und die Datenschutzerklärung", True, "needs_human"),
    ("Ich stimme der Weitergabe meiner Daten an Dritte zu (Datenschutz)", True, "needs_human"),
    ("Ich stimme der Speicherung meiner Daten für 24 Monate zu (Datenschutz)", True, "needs_human"),
    ("I agree to the processing of my personal data and the creation of an account", True, "needs_human"),
    ("Datenschutz: Weitergabe an Konzerngesellschaften", False, "leave"),
])
def test_checkbox_policy(label, required, expected):
    """Why: the checkbox rule in one table."""
    assert checkbox_decision(label, required) == expected


def test_redirect_target_on_blocked_host_is_refused():
    """Why: the page URL after a redirect is checked like the job URL."""
    with pytest.raises(PreSubmitError):
        refuse_blocked_url("https://at.linkedin.com/jobs/view/1")
    refuse_blocked_url("https://jobs.example.com/apply")
    refuse_blocked_url("")


def test_apply_url_and_posting_url_are_both_checked():
    """Why: a clean apply_url must not hide a LinkedIn posting URL."""
    job = make_job("other", "https://jobs.example.com/1")
    with pytest.raises(PreSubmitError):
        refuse_blocked_channel(job.__class__(**{**job.__dict__, "url": "https://www.linkedin.com/jobs/view/1"}))


@pytest.mark.parametrize("name,ok", [("CV_Beispiel_Firma_GmbH.pdf", True), ("Lebenslauf-beispiel-firma-gmbh.pdf", True),
                                     ("CV_Beispiel_Firma_GmbHX.pdf", False), ("CV_XBeispiel_Firma_GmbH.pdf", False),
                                     ("CV_Firma_Beispiel_GmbH.pdf", False)])
def test_cv_file_name_needs_company_as_whole_words(name, ok):
    """Why: a substring match would accept a CV made for 'Foobar' when the target is 'Foo'."""
    assert file_name_has_company(name, "Beispiel Firma GmbH") is ok


@pytest.mark.parametrize("title,text,ok", [
    ("Softwareentwickler (w/m/d)", "Softwareentwickler (w/m/d) bei Beispiel Firma", True),
    ("Softwareentwickler (w/m/d)", "Softwareentwicklerin bei Beispiel Firma", True),
    ("Senior Java Developer", "Senior Java Developer - Beispiel Firma careers", True),  # 3 of 3 words
    ("Senior Java Developer", "Java Developer job at Beispiel Firma", True),           # 2 of 3 words (67%)
    ("Senior Java Developer", "Java jobs at Beispiel Firma", False),                   # 1 of 3 words
    ("Softwareentwickler (w/m/d)", "Initiativbewerbung bei Beispiel Firma", False),
    ("Softwareentwickler (w/m/d)", "Karriere bei Beispiel Firma: alle offenen Stellen", False),
    ("Java Developer", "JavaScript Developer wanted at Beispiel Firma", False),       # whole words only
    ("Senior Java Developer", "Senior-Java-Developer at Beispiel Firma", True),        # separators split words
])
def test_page_must_show_most_title_words(title, text, ok):
    """Why: a generic careers page or an open-application form is not the job's form (S7)."""
    assert page_shows_title(text, title) is ok


def test_empty_title_is_not_proof():
    """Why: without title words nothing proves the page is the job's form."""
    assert not page_shows_title("anything", "(m/w/d)")


def test_cover_letter_must_name_the_company():
    """Why: a letter written for another employer is never uploaded."""
    job = make_job("other", "https://x.example.com")
    check_cover_letter(job)
    check_cover_letter(job.__class__(**{**job.__dict__, "cover_letter": ""}))
    with pytest.raises(PreSubmitError):
        check_cover_letter(job.__class__(**{**job.__dict__, "cover_letter": "Sehr geehrte Andere Firma AG, ..."}))


@pytest.mark.parametrize("letter,company,expected", [
    ("Sehr geehrtes MUSTER-Team,", "MUSTER IT GmbH", True),
    ("Ich bewerbe mich bei der Muster IT GmbH.", "MUSTER IT GmbH", True),
    ("Sehr geehrte Damen und Herren, bei Muster-IT ...", "MUSTER IT GmbH", True),
    ("Sehr geehrte Andere Firma AG,", "MUSTER IT GmbH", False),
    ("Wir lieben Musterfrau.", "MUSTER IT GmbH", False),
    ("Sehr geehrte Damen und Herren,", "Beispiel Firma GmbH", False),
    ("Hallo Beispiel-Team", "Beispiel Firma GmbH", True),
])
def test_letter_names_company(letter, company, expected):
    """Why: the letter check accepts the company's first name word or full name, but not another company."""
    assert letter_names_company(letter, company) is expected
