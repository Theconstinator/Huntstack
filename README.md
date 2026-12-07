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

A guided setup is being built: you enter your API key, your n8n details, answer a few questions and upload your CVs.

For now:

- Put your Sheet id and your n8n credential and workflow ids in `n8n/config.json`.
- Build the workflows with `python3 n8n/build.py`.
- Import `n8n/workflows/*.json` into n8n.
- Create the Google Sheet (tabs Settings, Profile, Models, Sources, Applications and others; the full layout ships with the guided setup) and put your fact bank and CV templates in Google Drive (`fact_bank_doc` and `template_<variant>` in Settings).
- Browser worker (optional): see `browser_worker/README.md`.

## Safety defaults

- Dry run unless `dry_run` is exactly FALSE in Settings: emails become Gmail drafts, and the browser worker fills forms (uploading your CV and contact data) but never clicks submit.
- It never solves captchas and never creates accounts.
- No LinkedIn or StepStone automation.
- Claims in a CV or letter come only from your fact bank.
- The browser worker's submit guards are all off by default.

## Development

```sh
node --test n8n/tests/apply_channels.test.js
browser_worker/.venv/bin/python -m pytest browser_worker -q
python3 n8n/build.py
```
