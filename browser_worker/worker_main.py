"""Why: entry point of the browser worker: replays unreported submit clicks, claims jobs from n8n one at a time, runs
the right adapter, reports the result, and survives any crash so one bad job never stops the run.

UPSTREAM: gateway_client.py (claim/result), worker_config.py, submit_journal.py, pre_submit_checks.py, adapters/,
          screenshots.py.
DOWNSTREAM: launchd (see launchd/ai.huntstack.worker.plist.example) or a manual `python -m browser_worker.worker_main`.

Claim sets the row to `claimed` and n8n never re-queues it, so every claimed job gets a result: clicked jobs through
the submit journal (replayed at the next start if /result failed), all others as reported here (crash -> failed).
"""
from __future__ import annotations

import fcntl
import logging
import random
import sys
import time
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from browser_worker.adapters import adapter_for_job, adapter_name
from browser_worker.cover_letter_pdf import render_cover_letter_pdf
from browser_worker.gateway_client import GatewayClient, GatewayError
from browser_worker.pre_submit_checks import (PreSubmitError, check_cover_letter, prepared_job_files,
                                              refuse_blocked_channel)
from browser_worker.screenshots import capture
from browser_worker.submit_flow import outcome_after_click
from browser_worker.submit_journal import SubmitJournal
from browser_worker.worker_config import WorkerConfig, load_config
from browser_worker.worker_types import AdapterContext, Claim, Deadline, Outcome

log = logging.getLogger("huntstack.worker")
JOB_TIMEOUT_SECONDS = 300
MAX_CLAIM_ERRORS = 3
JOURNAL_FILE = "submit_journal.jsonl"
# Why: during the replay these answers will never change (unknown id, request the gateway refuses), so retrying them
#      at every start would never end.
REPLAY_TERMINAL_CODES = (400, 404)


def dry_run_reason(claim: Claim, cfg: WorkerConfig) -> str:
    """Why: three independent guards must all allow a real submit: the job's dry_run, the local
    HUNTSTACK_ALLOW_SUBMIT=yes switch and the job's adapter in HUNTSTACK_SUBMIT_CHANNELS; '' means submit is allowed,
    anything else is the reason the job runs dry."""
    if claim.dry_run:
        return "dry run"
    if not cfg.allow_submit:
        return "dry run: HUNTSTACK_ALLOW_SUBMIT is not yes"
    if adapter_name(claim.job) not in cfg.submit_channels:
        return "channel not enabled for submit"
    return ""


def _run_job(pw, browser, cfg: WorkerConfig, gateway: GatewayClient, journal: SubmitJournal, claim: Claim) -> Outcome:
    """Why: the job itself; the deadline starts before the cover letter PDF and the context is always closed."""
    job = claim.job
    deadline = Deadline(JOB_TIMEOUT_SECONDS)
    log.info("job %s: adapter=%s company=%r title=%r", job.id, adapter_name(job), job.company, job.title)
    refuse_blocked_channel(job)
    check_cover_letter(job)
    with prepared_job_files(job) as files:
        if job.cover_letter.strip():
            files.letter_path = render_cover_letter_pdf(pw, job, files.directory)
        deadline.check("cover letter rendered")
        context = browser.new_context(locale="de-AT", timezone_id="Europe/Vienna", viewport={"width": 1280, "height": 900})
        page = None
        try:
            page = context.new_page()
            page.set_default_timeout(20000)
            reason = dry_run_reason(claim, cfg)
            ctx = AdapterContext(page=page, job=job, candidate=claim.candidate, dry_run=bool(reason), files=files,
                                 gateway=gateway, screenshot_dir=cfg.screenshot_dir, journal=journal,
                                 deadline=deadline, dry_run_reason=reason or "dry run")
            return adapter_for_job(job).run(ctx)
        except PreSubmitError:
            raise
        except Exception as e:  # crash-safe: screenshot while the page still exists, then a reported result
            log.exception("job %s crashed at %s (last page host: %s)", job.id, adapter_name(job), (urlparse(page.url).hostname or "-") if page else "-")
            shot = capture(page, cfg.screenshot_dir, job.id, "crash") if page is not None else None
            return Outcome("failed", f"{type(e).__name__}: {str(e)[:200]}", shot)
        finally:
            context.close()


def process_claim(pw, browser, cfg: WorkerConfig, gateway: GatewayClient, journal: SubmitJournal, claim: Claim) -> Outcome:
    """Why: runs one claimed job end to end and always returns an Outcome; a job id already in the submit journal is
    never opened again, a new id whose apply URL was already submitted goes to a human unopened, and a job whose submit
    was clicked can only end applied or submitted_unconfirmed."""
    job = claim.job
    try:
        if journal.seen(job.id):
            return Outcome("submitted_unconfirmed", "already in local submit journal; page not opened again")
        earlier = journal.id_for_apply_url(job.id, job.apply_url or job.url)
        if earlier:
            return Outcome("needs_human", f"apply_url already submitted under id {earlier}")
        outcome = _run_job(pw, browser, cfg, gateway, journal, claim)
    except PreSubmitError as e:
        outcome = Outcome("needs_human", str(e))
    except Exception as e:  # e.g. the PDF render or the context failed before the adapter ran
        log.exception("job %s crashed before the adapter ran", job.id)
        outcome = Outcome("failed", f"{type(e).__name__}: {str(e)[:200]}")
    if journal.clicked(job.id):
        outcome = outcome_after_click(outcome)
        journal.record_outcome(job.id, outcome.status, outcome.note)
    return outcome


def report(gateway: GatewayClient, journal: SubmitJournal, job_id: str, outcome: Outcome, replay: bool = False) -> bool:
    """Why: sends one result; 2xx or 409 (row already final) mark a journaled click as reported, and so do 400/404
    during the replay (with a note); anything else leaves it for the replay at the next start. True when n8n has the
    result or rejected it for good."""
    note = ""
    try:
        gateway.report_result(job_id, outcome.status, outcome.note, outcome.screenshot_b64)
    except GatewayError as e:
        if replay and e.status_code in REPLAY_TERMINAL_CODES:
            note = f"gateway rejected: {e.status_code}"
            log.warning("replayed result for %s: %s; not retried again, check this job by hand", job_id, note)
        elif e.status_code != 409:
            log.error("could not report result for %s: %s", job_id, e)
            return False
        else:
            log.warning("result for %s: row is already final (409)", job_id)
    except ValueError as e:
        log.error("could not report result for %s: %s", job_id, e)
        return False
    if journal.clicked(job_id):
        journal.record_reported(job_id, note)
    return True


def replay_unreported(gateway: GatewayClient, journal: SubmitJournal) -> None:
    """Why: a click whose result never reached n8n (crash, network) is reported now, before anything new is claimed."""
    for job_id, status, note in journal.unreported():
        log.info("replaying journaled submit for %s as %s", job_id, status)
        report(gateway, journal, job_id, Outcome(status, f"{note} (replayed from the local submit journal)"), replay=True)


def run_once(cfg: WorkerConfig, gateway: GatewayClient, journal: SubmitJournal) -> int:
    """Why: the claim loop: up to MAX_JOBS_PER_RUN jobs with random pauses, stopping when the queue is empty."""
    replay_unreported(gateway, journal)
    if not cfg.allow_submit:
        log.info("HUNTSTACK_ALLOW_SUBMIT is not yes: every job runs as a dry run")
    elif not cfg.submit_channels:
        log.info("HUNTSTACK_SUBMIT_CHANNELS is empty: every job runs as a dry run")
    done = 0
    claim_errors = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=cfg.headless)
        try:
            for _ in range(cfg.max_jobs_per_run):
                try:
                    claim = gateway.claim()
                except GatewayError as e:
                    log.error("claim failed: %s", e)  # a 500 means the server marked that row failed; try the next one
                    claim_errors += 1
                    if claim_errors >= MAX_CLAIM_ERRORS or e.status_code is None:
                        break
                    continue
                if claim is None:
                    reason = gateway.last_empty_reason
                    (log.error if reason.startswith("Applications lacks columns") else log.info)("nothing to do: %s", reason)
                    break
                if done:
                    pause = random.uniform(cfg.pace_min_seconds, cfg.pace_max_seconds)
                    log.info("pacing: waiting %.0fs before the next application", pause)
                    time.sleep(pause)
                log.info("job %s (%s, channel %s, dry_run=%s)", claim.job.id, claim.job.company, claim.job.channel,
                         dry_run_reason(claim, cfg) or "no")
                outcome = process_claim(pw, browser, cfg, gateway, journal, claim)
                log.info("job %s -> %s: %s", claim.job.id, outcome.status, outcome.note)
                report(gateway, journal, claim.job.id, outcome)
                done += 1
        finally:
            browser.close()
    return done


def main() -> int:
    """Why: CLI entry: takes a lock so overlapping launchd runs cannot both claim, then runs the loop."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    cfg = load_config()
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    with open(cfg.state_dir / "worker.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log.info("another worker run is active; exiting")
            return 0
        gateway = GatewayClient(cfg.gateway_url, cfg.gateway_key, cfg.gateway_header, cfg.worker_id)
        journal = SubmitJournal(cfg.state_dir / JOURNAL_FILE)
        log.info("run finished, %d job(s) processed", run_once(cfg, gateway, journal))
    return 0


if __name__ == "__main__":
    sys.exit(main())
