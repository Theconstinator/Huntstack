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

- **Job Agent v0** (weekdays 08:00): finds, scores and tailors jobs, applies or lists them. Re-applying: a posting whose earlier applications were all `rejected`, at a company last applied to 30+ days ago, is tried again under a new id (`<old id>~r2`, `~r3`, ...), with a CV variant other than the rejected one (when another exists). The 3-attempts-per-company limit still applies. This lives in the Job Agent itself because only it sees the new postings, so there is no separate reapply workflow; the run report counts re-applications.
  - Scoring: the `fast` model returns `fit` plus `must_haves_missing` (hard requirements the candidate clearly lacks: a required core technology stack, a core job function never done, a required degree or licence). Salary and years-of-experience numbers alone are not filters. Caps: core stack entirely missing, fit at most 35; Senior/Lead role in a function never done, at most 50. The run report shows the missing items per job. The `scoring_profile` text in the Sheet must say the same.
  - Fit adjustment in code: the model's score is kept as `fit_model` and the run report shows it next to the adjusted fit when they differ; the `fit` used for the floor, selection and report subtracts 15 points per missing must-have (at most 3 counted) and is capped at 35 when a missing item names a technology that also appears in the job title.
  - Application email: the model's `apply_email` is only used when the address is in the posting and appears within 200 characters after an application phrase ("Bewerbung", "senden Sie", "per E-Mail an", "send your application" ...). A posting that points to a portal ("online bewerben", "über unser Bewerbungsportal", "via our careers portal") clears it. A cleared email sends the job to `Apply manually`.
  - Expired postings: a job whose JobPosting `validThrough`, or a `DD.MM.YYYY` date after "Bewerbungsfrist", "deadline" or "apply by", is before today is dropped before scoring (no model call is spent) and counted in the run report. Other date formats are not parsed.
  - Company cooldown: a job is skipped when its company has any `Applications` or `Apply manually` row from the last 30 days (the same 30 days as re-applying after a rejection), or when a better job at that company was already selected in this run. The run report counts these skips.
  - Letter checks: a German letter must contain real umlauts or ß and no ASCII transliterations (ue, ae, ss for ü, ä, ß); letters that point out a missing requirement or hedge about a gap ("ehrlich gesagt", "no experience" ...) fail the local check, and the critic returns `self_undermining` quotes that block a version the same way.
  - Unsupported claims: local checks also fail a letter or CV that claims native-level language ("Muttersprache", "native speaker" ...) not in the fact bank, that uses a technology from `TECH_TERMS` (shared/tech_terms.js) missing from the fact bank, or that contains a phrase from the Profile row `banned_phrases`. The critic's `doubtful_claims` also covers implied skills, tools, levels and functions.
- **Inbox triage** (weekdays 07:00): reads Gmail received since `last_gmail_check` (a Gmail search that already pre-filters by keywords and skips ignored senders and your own mail), keeps mails whose subject or sender name has an application keyword or whose text has a strong phrase (e.g. "Ihre Bewerbung", "your application", "interview"), classifies each with the `fast` role (`rejection`, `interview_invite`, `acknowledgement`, `request_for_info`, `other`) and matches it to an `Applications` row by company name, then by sender domain (open applications first).
  - rejections, interview invites and info requests always add an `Agency report queue` row (kinds `rejection`, `interview_invite`, `info_request`) and update the matched `Applications` row if there is one. Interview invites also email `notify_email` immediately.
  - acknowledgements add one `application` row per application (status `acknowledged`, only from drafted/applied). Mails count as the same application when the first significant company word matches, they are within 3 days, and the roles match or one is blank or contains the other; rows already in the queue count too.
  - `other` mails are ignored. `Unmatched emails` gets only job mails with no recognisable company, or with a failed classification.
  - A row already in the target status is left alone, so re-running is safe. At most 200 messages (the oldest first) are handled per run; the rest follow on the next run.
  - Preview mode (`triage_preview` = TRUE) writes only to `Triage preview` and changes nothing else, including the checkpoint. It looks back `triage_lookback_days` instead of using `last_gmail_check`.
- **Evening summary** (weekdays 18:30): adds jobs of today with fit at or above `fit_floor` and status `parked` to `Apply manually` if missing, then emails `notify_email`: applied or drafted today, size of the manual list with a link, today's rejections, interviews and info requests, today's `Agency report queue` counts by kind, today's model cost (from `Log`), top 3 parked reasons.

Schedules follow `schedules_enabled` in `n8n/config.json`. A workflow also has to be activated (published) in n8n to run on schedule. Pause everything with `paused` = TRUE in `Settings`.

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

## Operating

- **Pause everything:** set `paused` to `TRUE` in the `Settings` tab. Every workflow checks it first.
- **Dry run:** `dry_run` = `TRUE` creates Gmail drafts instead of sending. Switch it off yourself when you trust the output.
- **Costs:** every model call is a row in the `Log` tab (tokens, cost in USD).

## Sheet keys the workflows expect

`Settings` tab (key / value):

- `paused`: TRUE stops every workflow at its first step.
- `dry_run`: TRUE creates Gmail drafts instead of sending.
- `daily_cap`: maximum applications per run day.
- `fit_floor`: minimum fit score for a job to be tailored.
- `cost_cap_per_app`: USD spent on one job before further model calls are skipped.
- `excluded_companies`: companies never applied to.
- `excluded_keywords`: job-title or posting keywords that drop a job.
- `allowed_cities`: cities (or areas) jobs may be located in.
- `notify_email`: recipient of the run report.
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

`Applications.status` values: `drafted`, `applied`, `parked`, plus (set by Inbox triage) `acknowledged`, `info_requested`, `interview`, `rejected`.

## Setup for a fresh clone

```bash
git config core.hooksPath .githooks
cp .env.example .env   # local only, git-ignored
```
