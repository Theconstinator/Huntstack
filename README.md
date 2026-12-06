# Huntstack

An n8n job application agent: finds postings, scores them, tailors a CV and cover letter from a fact bank, applies by email where possible, and tracks everything in a Google Sheet.

This repository is public. It holds **logic only**. Personal data (name, contact details, CVs, fact bank, profile, job history) lives in private Google Drive files and in n8n credentials, never here. A pre-commit hook blocks API keys, email addresses and document files.

## How it fits together

| Piece | Where it lives |
| --- | --- |
| Workflows | n8n Cloud, built from `n8n/` in this repo |
| Settings, tracker, logs, model choice | Private Google Sheet (tabs `Settings`, `Models`, `Applications`, `Apply manually`, `Companies`, `Log`) |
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

## Setup for a fresh clone

```bash
git config core.hooksPath .githooks
cp .env.example .env   # local only, git-ignored
```
