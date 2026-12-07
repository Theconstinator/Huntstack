"""Why: proves an adapter fills a saved local form, honours dry_run, and submits only when allowed, with no network
and no real site; also the helper the pytest adapter tests use.

UPSTREAM: tests/fixtures/*.html (offline copies of the form structures), the adapters, fake data only.
DOWNSTREAM: run by hand (`python -m browser_worker.smoke_test_dry_run`) and by tests/test_adapters_on_fixtures.py.
"""
from __future__ import annotations

import base64
import sys
import tempfile
from pathlib import Path
from typing import Any, NamedTuple

from playwright.sync_api import sync_playwright

from browser_worker.adapters import adapter_for_job
from browser_worker.cover_letter_pdf import render_cover_letter_pdf
from browser_worker.pre_submit_checks import company_file_slug, prepared_job_files
from browser_worker.submit_journal import SubmitJournal
from browser_worker.worker_types import AdapterContext, Candidate, Deadline, Job, Outcome

FIXTURES = Path(__file__).resolve().parent / "tests" / "fixtures"
FIXTURE_FILES = {"karriere": "karriere_at_apply_form.html", "personio": "personio_apply_form.html",
                 "other": "generic_apply_form.html"}
# Why: each fixture is served (by a local route, never the network) under a URL of the kind the real job carries, so
#      the adapter is chosen from the host exactly as in production.
FIXTURE_URLS = {"karriere": "https://bewerben.karriere.at/job/1", "personio": "https://beispiel.jobs.personio.de/job/1/apply",
                "other": "https://jobs.example.com/apply"}
# Why: obviously fake data, safe to keep in a public repo.
FAKE_CANDIDATE = Candidate(first_name="Max", last_name="Mustermann", email="max.mustermann@example.com",
                           phone="+43 660 1234567", country="Austria", salary_expectation="55000",
                           notice_period="1 Monat", city="Wien", postcode="1010",
                           german_level="C2", citizenship="Österreich")
MINIMAL_PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF"


class FakeGateway:
    """Why: stands in for the n8n LLM endpoint; maps fields by label keywords."""

    def ask_llm(self, system, user, schema):
        """Why: same signature as GatewayClient.ask_llm; answers from label keywords. It maps "Verfügbar ab" to
        notice_period on purpose: a model mistake the filler must refuse."""
        rules = [("full name", "full_name", ""), ("email", "email", ""), ("country", "country", "Austria"),
                 ("cover letter", "cover_letter", ""), ("verfügbar", "notice_period", ""),
                 ("gehalt", "salary_expectation", ""), ("salary", "salary_expectation", "")]
        out = []
        for line in user.splitlines():
            if not line.startswith("- idx="):
                continue
            idx = line.split()[1][len("idx="):]
            label = line.lower()
            hit = next(((s, o) for k, s, o in rules if k in label), ("unknown", ""))
            out.append({"idx": idx, "source": hit[0], "option": hit[1]})
        return {"fields": out}


def make_job(channel: str, url: str, company: str = "Beispiel Firma GmbH") -> Job:
    """Why: builds a fake job whose CV file name carries the company slug, as the real gateway does."""
    return Job(id="smoke-1", company=company, title="Softwareentwickler", url=url, apply_url=url, channel=channel,
               language="de", cover_letter="Sehr geehrte Damen und Herren,\n\nich bewerbe mich bei der Beispiel Firma GmbH.\n\nMit freundlichen Grüßen",
               cv_file_name=f"CV_{company_file_slug(company)}.pdf", cv_pdf_base64=base64.b64encode(MINIMAL_PDF).decode())


class FixtureRun(NamedTuple):
    outcome: Outcome
    submitted: bool  # whether the fixture's submit handler fired
    probe: Any  # value of the optional `probe` JS expression, evaluated after the adapter finished
    journal: list  # (id, phase) pairs written to the submit journal


def run_fixture(channel: str, dry_run: bool, query: str = "", company: str = "Beispiel Firma GmbH",
                probe: str = "", candidate: Candidate = FAKE_CANDIDATE) -> FixtureRun:
    """Why: runs the adapter for `channel` on its local fixture with a fresh temp submit journal."""
    url = FIXTURE_URLS[channel] + query
    fixture_html = (FIXTURES / FIXTURE_FILES[channel]).read_text(encoding="utf-8")
    job = make_job(channel, url, company)
    state = Path(tempfile.mkdtemp(prefix="hs_state_"))
    journal = SubmitJournal(state / "submit_journal.jsonl")
    with sync_playwright() as pw, prepared_job_files(job) as files:
        files.letter_path = render_cover_letter_pdf(pw, job, files.directory)
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.route(lambda u: u.startswith("http"), lambda route: route.fulfill(status=200, body="", content_type="text/html"))
        page.route(lambda u: u.split("?")[0] == FIXTURE_URLS[channel],
                   lambda route: route.fulfill(status=200, body=fixture_html, content_type="text/html; charset=utf-8"))
        ctx = AdapterContext(page=page, job=job, candidate=candidate, dry_run=dry_run, files=files,
                             gateway=FakeGateway(), screenshot_dir=state / "shots", journal=journal,
                             deadline=Deadline(300))
        outcome = adapter_for_job(job).run(ctx)
        # Why: "applied" is only returned after the confirmation text appeared, which only the fixture's submit
        #      handler writes, so it proves the submit fired without reading the (replaced) page.
        submitted = True if outcome.status == "applied" else bool(page.evaluate("window.__submitted === true"))
        probed = page.evaluate(probe) if probe else None
        browser.close()
    written = [(e["id"], e["phase"]) for e in journal.entries()]
    return FixtureRun(outcome, submitted, probed, written)


def main() -> int:
    """Why: command-line smoke test: every adapter in dry run must report filled_dry_run and never submit."""
    failed = False
    for channel in FIXTURE_FILES:
        outcome, submitted, _, _ = run_fixture(channel, dry_run=True)
        ok = outcome.status == "filled_dry_run" and not submitted and bool(outcome.screenshot_b64)
        print(f"{channel:9} dry_run -> {outcome.status:15} submitted={submitted} {'OK' if ok else 'FAIL'}  {outcome.note[:90]}")
        failed |= not ok
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
