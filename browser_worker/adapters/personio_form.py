"""Why: applies on jobs.personio.de forms, whose standard fields have stable names (first_name, email, documents.cv...).

UPSTREAM: AdapterContext; inspected on a live Personio form read-only (fields first_name, last_name, email, phone,
          available_from, salary_expectations, documents.cv, documents.cover-letter, Cloudflare Turnstile).
DOWNSTREAM: adapters/__init__.py. Employer-specific extra questions are handled by generic_form_filler.
available_from is left to generic_form_filler, which never types the notice period into it (a required start date is answered from the Profile, default today).
"""
from __future__ import annotations

import re
from urllib.parse import urlparse, urlunparse

from browser_worker.adapters.generic_form_filler import complete_remaining_fields
from browser_worker.page_helpers import open_page, type_into
from browser_worker.submit_flow import finish_application
from browser_worker.worker_types import AdapterContext, Outcome


def _apply_url(url: str) -> str:
    """Why: a Personio posting URL ends in /job/<id>; the form lives at /job/<id>/apply."""
    u = urlparse(url)
    if re.search(r"/job/\d+/?$", u.path):
        u = u._replace(path=u.path.rstrip("/") + "/apply")
    return urlunparse(u)


def run(ctx: AdapterContext) -> Outcome:
    """Why: fills the standard Personio fields and uploads, completes any extra questions, then submits via the shared flow."""
    page, c = ctx.page, ctx.candidate
    open_page(ctx, _apply_url(ctx.job.apply_url or ctx.job.url))
    if not page.locator("input[name='first_name']").count():
        return Outcome("needs_human", "Personio application form not found at the apply URL")
    values = {"first_name": c.first_name, "last_name": c.last_name, "email": c.email, "phone": c.phone,
              "salary_expectations": c.salary_expectation}
    for name, value in values.items():
        field = page.locator(f"input[name='{name}']")
        if value.strip() and field.count():
            type_into(field.first, value)
    page.locator("input[name='documents.cv']").set_input_files(str(ctx.files.cv_path))
    if ctx.files.letter_path and page.locator("input[name='documents.cover-letter']").count():
        page.locator("input[name='documents.cover-letter']").set_input_files(str(ctx.files.letter_path))
    problem = complete_remaining_fields(ctx)
    if problem:
        return problem
    # Why: only the application form's own button; a newsletter or search form elsewhere must never be submitted.
    submit = page.locator("form:has(input[name='first_name']) button[type=submit]")
    if submit.count() != 1:
        return Outcome("needs_human", f"Personio form has {submit.count()} submit buttons instead of 1")
    return finish_application(ctx, submit)
