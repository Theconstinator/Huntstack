# Browser worker

A local Python + Playwright worker that fills and (optionally) submits job applications that cannot go by email. It
claims one job at a time from n8n, fills the form, and reports the result back.

## Requirements

A Mac that is awake and logged in, Python 3, and Playwright (Chromium).

## Install and run

```sh
cd browser_worker
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium
cp .env.example .env     # then fill in your values
cd .. && browser_worker/.venv/bin/python -m browser_worker.worker_main
```

## Submit guards

Submit is clicked only if all three hold; otherwise the form is filled and screenshotted as a dry run.

- The job's `dry_run` flag from n8n is `false`.
- `HUNTSTACK_ALLOW_SUBMIT=yes` is set in `.env`.
- The job's adapter is listed in `HUNTSTACK_SUBMIT_CHANNELS` in `.env` (empty by default).

All settings are documented in `.env.example`.
