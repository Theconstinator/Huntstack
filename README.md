# Huntstack

An automated job-hunting assistant for Austria, built on n8n.

## What it does

- Finds job postings in Austria and scores how well they fit you.
- Tailors a CV and cover letter for each job, using only facts from your own fact bank.
- Applies by email or a web form, or prepares a draft for you to send.
- Tracks every job and application in a Google Sheet.
- Sends you a daily summary.

## What you need

- An LLM API key (for example Anthropic).
- An n8n instance.
- A Google account (Sheets, Drive, Gmail).
- Your CVs.
- Optional: a Mac to run the browser worker for web-form applications.

## Setup

You need a paid n8n Cloud plan or a self-hosted n8n (both have the API), an LLM API key, a Google account and your CVs. Then run:

```sh
python3 setup.py
```

It asks for your keys and a few questions, creates the Sheet and your CV templates, deploys the workflows and checks them. It saves its progress in `private/` (git-ignored) and can be run again to continue.

On the n8n free trial there is no API: run `python3 n8n/build.py`, import `n8n/workflows/*.json` by hand and fill the Sheet as described in `n8n/sheet_schema.json`.

Browser worker (optional): see `browser_worker/README.md`.

## Safety defaults

- Dry run unless `dry_run` is exactly FALSE in Settings: emails become Gmail drafts, and the browser worker fills forms (uploading your CV and contact data) but never clicks submit.
- It never solves captchas and never creates accounts.
- No LinkedIn or StepStone automation.
- Claims in a CV or letter come only from your fact bank.
- The browser worker's submit guards are all off by default.

## Development

```sh
node --test n8n/tests/*.test.js
python3 -m pytest -q n8n/tests tests
browser_worker/.venv/bin/python -m pytest browser_worker -q
python3 n8n/build.py
```
