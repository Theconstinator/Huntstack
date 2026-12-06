# Huntstack

An n8n job application agent: finds postings, scores them, tailors a CV and cover letter from a fact bank, applies by email where possible, and tracks everything in a Google Sheet.

This repository is public. It holds **logic only**. Personal data (name, contact details, CVs, fact bank, profile, job history) lives in private Google Drive files and in n8n credentials, never here. A pre-commit hook blocks API keys, email addresses and document files. The Google Sheet id appears in `n8n/config.json` and the generated workflow JSON by design; it is useless without access because the Sheet and Drive files are shared only with the owner's accounts.

## How it fits together

| Piece | Where it lives |
| --- | --- |
| Workflows | n8n Cloud, built from `n8n/` in this repo |
| Settings, tracker, logs, model choice | Private Google Sheet (tabs `Settings`, `Models`, `Profile`, `Sources`, `Applications`, `Apply manually`, `Companies`, `Log`) |
| CV templates, fact bank, generated CVs | Private Google Drive folder |
| API keys and Google sign-ins | n8n credentials |

### Model-agnostic by design

No workflow calls an AI provider directly. Every model call goes through the **LLM Router** sub-workflow and asks for a **role**:

- `fast`: classification, extraction, scoring, checking
- `writer`: CV and cover letter text

The `Models` tab maps each role to a provider, model, prices and extra parameters. Supported providers: `anthropic`, `openai`, `openrouter`, `gemini`. To switch a role, edit its row; to add a provider, create its n8n credential, put its id in `n8n/config.json`, rebuild and re-upload the router (its HTTP node is disabled until a credential exists).

The router also enforces the shared rules: prompt caching on the system prompt, JSON-only answers (structured outputs where the provider supports them), one retry on invalid JSON, a per-job cost cap, removal of em dashes and middle dots, and one row per call in the `Log` tab with tokens and cost.

## Repository layout

```
n8n/
  build.py          builds n8n/workflows/*.json from src/ and config.json
  config.json       n8n credential and workflow ids, sheet id (references only, no secrets)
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
- `last_gmail_check`: timestamp of the last mailbox check.

`Profile` tab (key / value):

- `scoring_profile`: description of the candidate used when scoring fit.
- `cv_variants`: the CV variants available and when each applies.
- `cv_placeholders`: JSON list of template placeholders with their limits and bullet counts.
- `allowed_titles`: job titles the candidate accepts.

## Setup for a fresh clone

```bash
git config core.hooksPath .githooks
cp .env.example .env   # local only, git-ignored
```
