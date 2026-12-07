# Browser worker (Phase 3b)

A local Python + Playwright worker that submits job applications that cannot go by email. It runs on the owner's Mac,
claims one job at a time from n8n, fills the application form, and reports the result back. It holds logic only: no
personal data, secrets or documents are in this folder.

Never automated: LinkedIn and StepStone (refused in code). Captcha widgets are never touched: no stealth plugins, no
solving services. The worker submits only if the widget has already passed by itself (or is an invisible reCAPTCHA that
runs on submit); otherwise it reports `needs_captcha`.

## How a run works

0. Every click recorded in the local submit journal (see below) whose result never reached n8n is reported first.
1. `POST .../huntstack-worker/claim` returns a job (with CV PDF and cover letter), the candidate's contact data and `dry_run`,
   and sets the row to `claimed`. n8n never re-queues a claimed row, so the worker always sends a result for it.
   No job (paused, queue empty, missing contact rows, `Applications lacks columns: ...`) ends the run; the reason is
   logged. An HTTP 500 on claim (CV export failed, row already marked failed by n8n) is logged and the next claim is tried.
   Claim is not idempotent, so it is retried only when the connection failed before the request was sent; a claim
   that times out (150 s) or loses its answer ends the run with an error log, and the row it may have locked stays
   `claimed` (listed by the evening summary).
2. A job whose id is already in the submit journal is not opened again: it is reported `submitted_unconfirmed`
   ("already in local submit journal"). A new id whose apply URL was already submitted under another id (for example a
   re-apply after a rejection) is not opened either: it is reported `needs_human` ("apply_url already submitted under
   id ...").
3. LinkedIn/StepStone (by channel, posting URL or apply URL) give `needs_human`. The CV goes to a fresh temp dir; its file
   name must contain the company slug as whole words, else `needs_human`. A cover letter that does not name the company
   gives `needs_human`; otherwise it is rendered to a PDF. Both files are deleted after the job.
4. The adapter is chosen from the apply URL host: `karriere_at_form`, `personio_form`, else `generic_form_filler`. After the
   page loads, its final URL is checked again for LinkedIn/StepStone (redirects).
5. Before submit (`submit_flow.finish_application`): the page URL is checked again, the page must show the company name
   and at least 60% of the job title's meaningful words (a generic careers page or Initiativbewerbung form gives
   `needs_human`), captchas are checked, a full-page screenshot is taken.
6. `POST .../result` with `applied | filled_dry_run | needs_captcha | needs_human | failed | submitted_unconfirmed`, a note and
   the screenshot (PNG, downscaled above 1.5 MB; sent with the first attempt only). HTTP 409 means the row is already
   final and counts as reported. A crash before the submit click gives `failed`.
7. Between applications it waits 20-60 s. At most `MAX_JOBS_PER_RUN` (default 10) jobs per run; only one run at a time
   (lock file). Each job has a 300 s budget, starting before the PDF render, checked between steps (never by a signal).

### Submitting: three guards

The worker clicks submit only if all are true:

- the claim's `dry_run` is `false` (a missing `dry_run` counts as true),
- `browser_worker/.env` has `HUNTSTACK_ALLOW_SUBMIT=yes` (exactly `yes`; anything else or no line means no), and
- the job's adapter is listed in `HUNTSTACK_SUBMIT_CHANNELS` in `browser_worker/.env` (comma list of `karriere_at`,
  `personio`, `generic`; default empty, so nothing submits). The adapter comes from the apply URL host, not the
  channel label. Enable one adapter at a time, after its dry runs were reviewed.

Otherwise everything is filled and screenshotted but submit is never clicked; the status is `filled_dry_run` and the
note names the reason (for example "channel not enabled for submit").
The click happens in one function only (`submit_flow.finish_application`).

### Submit journal and statuses after the click

`browser_worker/state/submit_journal.jsonl` (git-ignored) is append-only. Before the real click the worker does a trial
click (checks the button is clickable without clicking), then writes `{id, apply_url, ts, phase: "clicking"}` and fsyncs.
After the click the only possible statuses are `applied` (confirmation text such as "Vielen Dank für Ihre Bewerbung"
appeared; a bare "Vielen Dank" does not count) or `submitted_unconfirmed` (anything else, with the detail in the note,
including crashes, timeouts, validation errors or a captcha after the click). That status is journaled as `outcome`; once
`/result` answers 2xx or 409, `{id, phase: "reported"}` is appended. Unreported clicks are replayed at the next start until
n8n accepts them; a replay answered 400 or 404 is final too (`reported` with note "gateway rejected: <code>", plus a
warning in the log: check that job by hand). Never delete this file while it holds unreported clicks.

### Checkboxes

The label is read from the box itself (its label element, aria-label or aria-labelledby); only a box without one uses the
text of its nearest container, and a container with several checkboxes is ambiguous (`needs_human`). "Required" comes only
from the box's own attributes and its own label. Labels longer than 400 characters go to a human.

Only a required privacy/data-protection consent for this application is ticked. Job-alert, newsletter and candidate-pool
boxes (Talentpool, Talentdatenbank, Bewerberpool, Kandidatenpool, Bewerberdatenbank) and extra consents (terms/AGB,
accounts, profiles, sharing with third parties, group companies or partners, longer retention) are never ticked; if such a
box is required, or a required box is not understood, the job goes to `needs_human`. Every pre-ticked box the worker does
not deliberately tick is unticked.

### Other fields

The generic filler asks the gateway's LLM (role `fast`) which candidate key answers each field; it never sees the values.
A notice period is never typed into a start-date field. A required start date is answered from `contact_available_from`, default today (the owner's stated availability); optional ones stay empty.
If the gateway answers 429 (daily LLM cap) the job ends `needs_human` with the note "llm daily cap reached". A form that
needs an emailed verification code is not supported and ends `needs_human`.

## Setup

```sh
cd browser_worker
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium
cp .env.example .env     # then fill in HUNTSTACK_GATEWAY_URL and HUNTSTACK_GATEWAY_KEY
```

`.env` keys: `HUNTSTACK_GATEWAY_URL` (n8n webhook base, without `/huntstack-worker`), `HUNTSTACK_GATEWAY_KEY`,
`HUNTSTACK_GATEWAY_HEADER` (default `X-Huntstack-Key`), `HUNTSTACK_WORKER_ID`, `MAX_JOBS_PER_RUN`, `HEADLESS`,
`PACE_MIN_SECONDS`, `PACE_MAX_SECONDS`, `HUNTSTACK_ALLOW_SUBMIT` (`yes` to allow real submits),
`HUNTSTACK_SUBMIT_CHANNELS` (adapters allowed to submit; see above).

### karriere.at login (only if the guest option is missing)

The form is used as a guest whenever karriere.at offers "Als Gast fortfahren". If a posting demands a login, the worker
reads two Keychain entries, and reports `needs_human` if they are missing. It never creates accounts.

```sh
security add-generic-password -s huntstack-karriere -a email    -w 'YOUR_LOGIN_EMAIL'
security add-generic-password -s huntstack-karriere -a password -w 'YOUR_PASSWORD'
```

## Run once

From the repo root:

```sh
browser_worker/.venv/bin/python -m browser_worker.worker_main
```

Screenshots are also saved to `browser_worker/screenshots/` (git-ignored, they show personal data).

## Tests

```sh
browser_worker/.venv/bin/python -m pytest browser_worker                  # unit + offline fixture tests
browser_worker/.venv/bin/python -m browser_worker.smoke_test_dry_run      # dry-run smoke test, no network
```

## Schedule with launchd

Copy `launchd/ai.huntstack.worker.plist.example` to `~/Library/LaunchAgents/ai.huntstack.worker.plist`, replace the
`/ABSOLUTE/PATH/TO/Huntstack` placeholders, then `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ai.huntstack.worker.plist`.
It runs every 30 minutes from 08:00 to 19:00, Monday to Friday. The Mac must be awake and logged in.

## Files

| File | Why |
| --- | --- |
| `worker_main.py` | claim loop, pacing, crash safety |
| `gateway_client.py` | HTTP to n8n with timeouts and retries |
| `pre_submit_checks.py` | blocked channels and hosts, CV file name, cover letter, company and title checks, checkbox rule |
| `captcha_detection.py` | read-only captcha detection |
| `submit_flow.py` | the only place that clicks submit |
| `submit_journal.py` | append-only record of submit clicks; prevents double applications |
| `adapters/karriere_at_form.py`, `personio_form.py`, `generic_form_filler.py` | the forms |
| `screenshots.py`, `cover_letter_pdf.py`, `page_helpers.py`, `worker_config.py`, `worker_types.py` | support |
