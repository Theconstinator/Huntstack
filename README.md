# Huntstack

An n8n job application agent: finds postings, scores them, tailors a CV and cover letter from a fact bank, applies by email where possible, and tracks everything in a Google Sheet.

This repository is public. It holds **logic only**. Personal data (name, contact details, CVs, fact bank, profile, job history) lives in private Google Drive files and in n8n credentials, never here. A pre-commit hook blocks API keys, email addresses and document files. The Google Sheet id appears in `n8n/config.json` and the generated workflow JSON by design; it is useless without access because the Sheet and Drive files are shared only with the owner's accounts.

## How it fits together

| Piece | Where it lives |
| --- | --- |
| Workflows | n8n Cloud, built from `n8n/` in this repo |
| Settings, tracker, logs, model choice | Private Google Sheet (tabs `Settings`, `Models`, `Profile`, `Sources`, `Applications`, `Apply manually`, `Companies`, `Log`, plus `Agency report queue`, `Unmatched emails`, `Triage preview` for Inbox triage) |
| CV templates, fact bank, generated CVs | Private Google Drive folder |
| API keys and Google sign-ins | n8n credentials |

### Model-agnostic by design

No workflow calls an AI provider directly. Every model call goes through the **LLM Router** sub-workflow and asks for a **role**:

- `fast`: classification, extraction, scoring, checking
- `writer`: CV and cover letter text

The `Models` tab maps each role to a provider, model, prices and extra parameters. Supported providers: `anthropic`, `openai`, `openrouter`, `gemini`. To switch a role, edit its row; to add a provider, create its n8n credential, put its id in `n8n/config.json`, rebuild and re-upload the router (its HTTP node is disabled until a credential exists).

The router also enforces the shared rules: prompt caching on the system prompt, JSON-only answers (structured outputs where the provider supports them), one retry on invalid JSON, a per-job cost cap, removal of em dashes and middle dots, and one row per call in the `Log` tab with tokens and cost.

## Workflows

- **Job Agent v0** (weekdays hourly 08:00-18:00 Europe/Vienna, cron `0 8-18 * * 1-5`): finds, scores and tailors jobs, applies or lists them. Re-applying: a posting whose earlier applications were all `rejected`, at a company last applied to 30+ days ago, is tried again under a new id (`<old id>~r2`, `~r3`, ...), with a CV variant other than the rejected one (when another exists). This lives in the Job Agent itself because only it sees the new postings, so there is no separate reapply workflow; the run report (when enabled) counts re-applications.
  - Scoring: the `fast` model returns `fit` plus `must_haves_missing` (hard requirements the candidate clearly lacks: a required core technology stack, a core job function never done, a required degree or licence). Salary and years-of-experience numbers alone are not filters. Caps: core stack entirely missing, fit at most 35; Senior/Lead role in a function never done, at most 50. The run report shows the missing items per job. The `scoring_profile` text in the Sheet must say the same.
  - Fit adjustment in code: the model's score is kept as `fit_model` and the run report shows it next to the adjusted fit when they differ; the `fit` used for the floor, selection and report subtracts 15 points per missing must-have (at most 3 counted) and is capped at 35 when a missing item names a technology that also appears in the job title.
  - Application email: the model's `apply_email` is only used when the address is in the posting and appears within 200 characters after an application phrase ("Bewerbung", "senden Sie", "per E-Mail an", "send your application" ...). A posting that points to a portal ("online bewerben", "über unser Bewerbungsportal", "via our careers portal") clears it. A cleared email sends the job to `Apply manually`.
  - Expired postings: a job whose JobPosting `validThrough`, or a `DD.MM.YYYY` date after "Bewerbungsfrist", "deadline" or "apply by", is before today is dropped before scoring (no model call is spent) and counted in the run report. Other date formats are not parsed.
  - Volume mode: finding a job is a numbers game, so there are no company limits (no cooldown, no attempts limit, several jobs at one company per run are fine); the target is 25 to 50 applications per weekday. A posting is still never handled twice (known ids), and excluded companies and keywords and the location filter still apply.
  - Daily total: `applied_today` counts today's `Applications` rows (except `parked`) plus today's `Apply manually` rows (tailored applications the owner submits by hand); a job in both tabs (parked jobs are written to both) counts once, by id. Room = `daily_cap` minus that total.
  - Hourly top-ups: each run selects at most `min(room, run_cap)` jobs, so the day fills gradually. Right after loading the run context, a run with no room left ends at once, without scouting or scoring (no model cost).
  - Silent runs: the run report email is off by default (`run_report_email`) and, when enabled, is sent only when the run processed at least one job; runs that find nothing new, select nothing or have no room end silently (the 18:30 Evening summary covers the day).
  - Letter checks: a German letter must contain real umlauts or ß and no ASCII transliterations (ue, ae, ss for ü, ä, ß); letters that point out a missing requirement or hedge about a gap ("ehrlich gesagt", "no experience" ...) fail the local check, and the critic returns `self_undermining` quotes that block a version the same way.
  - Unsupported claims: local checks also fail a letter or CV that claims native-level language ("Muttersprache", "native speaker" ...) not in the fact bank, that uses a technology from `TECH_TERMS` (shared/tech_terms.js) missing from the fact bank, or that contains a phrase from the Profile row `banned_phrases`. The critic's `doubtful_claims` also covers implied skills, tools, levels and functions.
- **Inbox triage** (weekdays 07:00): reads Gmail received since `last_gmail_check` (a Gmail search that already pre-filters by keywords and skips ignored senders and your own mail), keeps mails whose subject or sender name has an application keyword or whose text has a strong phrase (e.g. "Ihre Bewerbung", "your application", "interview"), classifies each with the `fast` role (`rejection`, `interview_invite`, `acknowledgement`, `request_for_info`, `other`) and matches it to an `Applications` row by company name, then by sender domain (open applications first).
  - rejections, interview invites and info requests always add an `Agency report queue` row (kinds `rejection`, `interview_invite`, `info_request`) and update the matched `Applications` row if there is one. Interview invites also email `notify_email` immediately.
  - acknowledgements add one `application` row per application (status `acknowledged`, only from drafted/applied). Mails count as the same application when the first significant company word matches, they are within 3 days, and the roles match or one is blank or contains the other; rows already in the queue count too.
  - `other` mails are ignored. `Unmatched emails` gets only job mails with no recognisable company, or with a failed classification.
  - A row already in the target status is left alone, so re-running is safe. At most 200 messages (the oldest first) are handled per run; the rest follow on the next run.
  - Preview mode (`triage_preview` = TRUE) writes only to `Triage preview` and changes nothing else, including the checkpoint. It looks back `triage_lookback_days` instead of using `last_gmail_check`.
- **Evening summary** (weekdays 18:30): adds jobs of today with fit at or above `fit_floor` and status `parked` to `Apply manually` if missing, then emails `notify_email`: applied or drafted today, size of the manual list with a link, today's browser worker results by status, rows stuck in `claimed`, today's rejections, interviews and info requests, today's `Agency report queue` counts by kind, today's model cost (from `Log`), `Parked today: N` with the top 5 parked reasons. It is the only routine email; crash alerts (Error handler) and Inbox triage interview notices are separate. Source pages that failed and unscored jobs appear only in the optional run report.

Schedules follow `schedules_enabled` in `n8n/config.json`. A workflow also has to be activated (published) in n8n to run on schedule. Pause everything with `paused` = TRUE in `Settings`.

## Phase 3: local browser worker (n8n side)

Postings without an accepted apply email are no longer all sent to `Apply manually`. The Job Agent detects the application channel from the posting page (`n8n/src/shared/apply_channels.js` holds all rules: karriere.at form, Personio, rexx, softgarden, eRecruiter, SuccessFactors, Workday, Greenhouse, Lever, join.com, onlyfy, company page, email, LinkedIn, StepStone). Automatable channels (`karriere_at`, `personio`, `rexx`, `softgarden`, `greenhouse`, `lever`, `join`, `onlyfy`, `company_form`) get an `Applications` row with status `queued_portal`, `platform` = channel, `apply_url` and `cv_doc_id`, and are not added to `Apply manually`. All other channels (`workday`, `erecruiter`, `successfactors`, `linkedin`, `stepstone`, `email` without an accepted address, `unknown`) still go to `Apply manually`, with the channel named in the reason. LinkedIn and StepStone are never automated.

A worker on the owner's Mac (built separately) does the browsing. It never touches Google: it talks only to the **Worker gateway** workflow (webhooks under `/webhook/huntstack-worker/`, header auth with the credential `workerGatewayHeaderAuth`; a missing or wrong header is refused by n8n before the workflow runs). Bad bodies get 400, an unknown result id 404, a result for a row that is not `claimed` 409, a daily LLM cap hit 429, a failing Sheet, Drive or model call 500.

| Endpoint | Request body | Response |
| --- | --- | --- |
| `claim` | `{"worker_id"}` | `{"job":{"id","company","title","url","apply_url","channel","language","cover_letter","cv_file_name","cv_pdf_base64"},"candidate":{"first_name","last_name","email","phone","city","postcode","country","linkedin","salary_expectation","notice_period","work_permit"},"dry_run"}` or `{"job":null,"reason"}` (nothing queued, paused, or Profile rows missing) |
| `result` | `{"id","status","note","screenshot_b64"?}` | `{"ok":true}` |
| `llm` | `{"role":"fast","system","user","schema","max_tokens"}` | `{"ok","data","error"}`, or 429 over the daily cap |

- `claim` picks the oldest `queued_portal` row and writes `status` = `claimed` and `worker_lock` = `<worker_id>|<ISO time>` in one update, then exports the tailored CV Doc as PDF. It refuses a Doc whose name does not contain the company (row becomes `failed`). `language` is guessed from the cover letter. Nothing is claimed when `paused` is TRUE. A `claimed` row is never re-queued automatically; the Evening summary lists rows still `claimed` as "stuck in browser worker: N" (they count as applied for the daily total). If `Applications` lacks the columns `worker_lock`, `apply_url` or `cv_doc_id`, the claim answers `{"job":null,"reason":"Applications lacks columns: ..."}`.
- While picking, a queued row without `apply_url` or `cv_doc_id`, or whose `apply_url` equals that of another row in any status other than `queued_portal` or `parked`, is set to `needs_human` (`worker_note` says why) and appended to `Apply manually`; the next row is picked.
- `result` statuses: `applied`, `filled_dry_run`, `needs_captcha`, `needs_human`, `failed`, `submitted_unconfirmed`. Only a `claimed` row accepts a result. It sets the row's status, `worker_note` and `updated_at` and clears `worker_lock`. `needs_human`, `failed`, `needs_captcha` and `filled_dry_run` are also appended to `Apply manually` with the note and the CV link (`submitted_unconfirmed` is not: the application probably went out; if that append fails the result is still accepted). A screenshot (PNG) is uploaded to `applications_folder` as `<cv_file_name>_<status>.png` and its link is appended to `worker_note`. The Evening summary counts today's worker results by status.
- `llm` forwards to the LLM Router (role `fast` only, logged as workflow `Worker gateway`). At most `worker_llm_daily_cap` calls per day (Settings, default 50, counted from today's `Log` rows of that workflow); beyond that the answer is 429.
- **How `dry_run` governs submission:** the gateway sends `dry_run` with every claim. `TRUE` (or anything other than `FALSE`): the worker fills the form, takes a screenshot and reports `filled_dry_run`, never submitting. `FALSE`: the worker submits automatically (no approval step), but only if both local guards on the Mac also allow it: `HUNTSTACK_ALLOW_SUBMIT=yes` and the job's adapter listed in `HUNTSTACK_SUBMIT_CHANNELS`. It never touches a captcha widget: it submits only if the widget passed by itself, otherwise it reports `needs_captcha`. **A dry run is not offline:** when the form has file inputs or contact fields, the worker still uploads the CV PDF and enters the contact data on the employer's ATS; it never creates accounts. Only the final submit is skipped.
- **Required-field guard:** right before the final click (or the `filled_dry_run` result) the worker lists visible required fields (required attribute, `aria-required`, a label ending in `*` or containing `(erforderlich)`/`(required)`) that are still empty. Common employer questions (start date, salary, German level, citizenship, notice period, work permit) are answered from the Profile keys below; anything else stays empty. A real run then reports `needs_human` (`required fields empty: <labels>`) before any click; a dry run reports `filled_dry_run` with the same text in the note. Nothing is guessed, except that a start date defaults to today (the owner's stated availability).

New `Applications` columns (add to the header row): `apply_url`, `cv_doc_id`, `worker_lock`, `worker_note`. New `Profile` rows (key / value, private values): `contact_first_name`, `contact_last_name`, `contact_email` (these three are required), `contact_phone`, `contact_city`, `contact_postcode`, `contact_country`, `contact_linkedin`, `contact_salary_expectation`, `contact_notice_period`, `contact_work_permit`, and optional screening answers `contact_german_level` (comma-separated preference list such as `Muttersprache, C2`, tried in order against the select's option text; a text field gets the first entry), `contact_citizenship` and `contact_available_from` (`dd.mm.yyyy`; empty means today). New `Applications.status` values: `queued_portal`, `claimed`, `filled_dry_run`, `needs_captcha`, `needs_human`, `failed`, `submitted_unconfirmed`. New `Settings` key: `worker_llm_daily_cap` (default 50).

Setup in n8n: create an `HTTP Header Auth` credential (a header such as `X-Huntstack-Key` with a long random value), put its id in `credentials.workerGatewayHeaderAuth` in `n8n/config.json`, rebuild, upload `n8n/workflows/worker-gateway.json`, put the workflow id in `workflows.worker_gateway`, and activate it. Design and decisions: `docs/phase3_browser_worker_design.md`.

## Repository layout

```
n8n/
  build.py          builds n8n/workflows/*.json from src/ and config.json
  config.json       n8n credential and workflow ids, sheet id, schedules_enabled (references only, no secrets)
  src/              JavaScript for every Code node, one file per node
  workflows/        generated workflow JSON (do not edit by hand)
.githooks/          pre-commit guard against secrets and personal data
```

Rebuild after editing anything in `src/` or `config.json`:

```bash
python3 n8n/build.py
```

The build fails, naming the file and line, if a Code node body uses a global the n8n Cloud sandbox lacks (see `SANDBOX_MISSING_GLOBALS` in `n8n/workflow_building_blocks.py`); `//` comment lines are ignored.

## Operating

- **Pause everything:** set `paused` to `TRUE` in the `Settings` tab. Every workflow checks it first.
- **Dry run:** `dry_run` = `TRUE` creates Gmail drafts instead of sending. Switch it off yourself when you trust the output.
- **Costs:** every model call is a row in the `Log` tab (tokens, cost in USD).

## Sheet keys the workflows expect

`Settings` tab (key / value):

- `paused`: TRUE stops every workflow at its first step.
- `dry_run`: TRUE creates Gmail drafts instead of sending.
- `daily_cap`: maximum applications per day (Applications except parked, plus Apply manually, deduplicated by id).
- `run_cap`: maximum jobs selected per run (default 8 if missing).
- `fit_floor`: minimum fit score for a job to be tailored.
- `cost_cap_per_app`: USD spent on one job before further model calls are skipped.
- `excluded_companies`: companies never applied to.
- `excluded_keywords`: job-title or posting keywords that drop a job.
- `allowed_cities`: cities (or areas) jobs may be located in.
- `notify_email`: recipient of the evening summary and, when enabled, the run report.
- `run_report_email`: TRUE sends the per-run "Job Agent run <date>" email (default FALSE when missing or empty).
- `error_report_email`: recipient of crash alerts from the error handler.
- `candidate_name`: name used for signing and CV file names.
- `fact_bank_doc`: Drive id of the fact bank document.
- `applications_folder`: Drive folder id where generated CVs are stored.
- `template_<cv variant>`: Drive id of the CV template for that variant.
- `last_gmail_check`: ISO time of the newest mail Inbox triage has processed (it updates this itself).
- `triage_keywords`: optional, comma-separated words that must appear in a mail's subject or sender name for it to be classified (default: Bewerbung, application, Absage, leider, interview, Vorstellungsgespräch, Vorstellungsgespraech, Einladung, candidate, Kandidat, Ihre Unterlagen).
- `triage_ignore_senders`: optional, comma-separated sender domains or addresses that Inbox triage skips before classification (default: github.com, noreply.github.com, ycombinator.com).
- `triage_preview`: TRUE runs Inbox triage in preview mode (see above).
- `triage_lookback_days`: days of mail Inbox triage looks at in preview mode (default 14).

`Profile` tab (key / value):

- `scoring_profile`: description of the candidate used when scoring fit.
- `cv_variants`: the CV variants available and when each applies.
- `cv_placeholders`: JSON list of template placeholders with their limits and bullet counts.
- `allowed_titles`: job titles the candidate accepts.
- `banned_phrases`: stock phrases a cover letter must not contain; one per line, case-insensitive substrings. Empty or missing means no check.

Extra tabs (first row = headers):

- `Agency report queue`: applications, rejections, invites and info requests to report to the job agency; columns `date`, `company`, `title`, `kind`, `gmail_link`, `tracker_id`
- `Unmatched emails`: `date`, `from`, `subject`, `type`, `company`, `role`, `gmail_link`
- `Triage preview`: `date`, `from`, `subject`, `type`, `company`, `role`, `matched_application_id`, `planned_action`

`Applications.status` values: `drafted`, `applied`, `parked`, `queued_portal`, `claimed` and the worker statuses (see Phase 3), plus (set by Inbox triage) `acknowledged`, `info_requested`, `interview`, `rejected`.

## Setup for a fresh clone

```bash
git config core.hooksPath .githooks
cp .env.example .env   # local only, git-ignored
```
