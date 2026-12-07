"""Why: the only code that talks to n8n (claim a job, report the result, call the LLM), with timeouts and retries so a
flaky network does not lose a result.

UPSTREAM: the n8n webhooks under {base}/huntstack-worker/ (claim, result, llm) and worker_config.py. Claim marks the
          row `claimed` and is not idempotent (a repeated claim locks another row), so it is only retried when the
          request never reached the server; result accepts `claimed` rows and answers 409 when the row is
          already final; llm accepts role "fast" only and answers 429 when its daily cap is reached.
DOWNSTREAM: worker_main.py (claim and result), adapters/generic_form_filler.py (ask_llm).
"""
from __future__ import annotations

import logging
import time
from typing import Optional

import httpx

from browser_worker.worker_types import Candidate, Claim, Job, RESULT_STATUSES

log = logging.getLogger("huntstack.gateway")
# Why: errors raised before any byte reached the server; only these are safe to retry for a non-idempotent call.
NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)
# Why: a claim reads the Sheets, writes the lock and exports the CV from Drive before it answers.
CLAIM_TIMEOUT_SECONDS = 150


class GatewayError(Exception):
    """Raised when the gateway cannot be reached or answers with an error (status_code is None for network errors)."""

    def __init__(self, message: str, status_code: Optional[int] = None, maybe_processed: bool = False):
        """Why: keeps the HTTP status so callers can tell 409 (already final) and 429 (LLM cap) from other errors, and
        whether the server may have acted on a request whose answer was lost (maybe_processed)."""
        super().__init__(message)
        self.status_code = status_code
        self.maybe_processed = maybe_processed


class GatewayClient:
    """Why: one HTTP client with the shared key header for all gateway calls."""

    def __init__(self, base_url: str, key: str, header_name: str, worker_id: str,
                 client: Optional[httpx.Client] = None, backoff_seconds: float = 2.0):
        """Why: settings come from worker_config.py; client and backoff are injectable so tests need no network."""
        self.base = base_url.rstrip("/") + "/huntstack-worker"
        self.worker_id = worker_id
        self.backoff = backoff_seconds
        self.last_empty_reason = ""
        self.client = client or httpx.Client()
        self.headers = {header_name: key, "Content-Type": "application/json"}

    def _post(self, path: str, payload: dict, timeout: float, attempts: int, retry_5xx: bool = True,
              retry_429: bool = True, first_try_extra: Optional[dict] = None, idempotent: bool = True) -> dict:
        """Why: one POST with retries on network errors, 429 and 5xx (each can be switched off); other 4xx fail at once.
        first_try_extra (e.g. a large screenshot) is sent on the first attempt only. A non-idempotent call
        (idempotent=False) is retried only when the request never reached the server; a lost answer raises
        GatewayError with maybe_processed=True."""
        last = "no attempt made"
        for attempt in range(attempts):
            body = {**payload, **first_try_extra} if first_try_extra and attempt == 0 else payload
            try:
                r = self.client.post(f"{self.base}/{path}", json=body, headers=self.headers, timeout=timeout)
                retryable = (r.status_code >= 500 and retry_5xx) or (r.status_code == 429 and retry_429)
                if retryable:
                    last = f"HTTP {r.status_code}"
                elif r.status_code >= 400:
                    raise GatewayError(f"{path}: HTTP {r.status_code}", r.status_code)
                else:
                    return r.json() if r.content else {}
            except httpx.TransportError as e:
                last = type(e).__name__
                if not idempotent and not isinstance(e, NOT_SENT_ERRORS):
                    raise GatewayError(f"{path}: {last} after the request was sent; not retried", maybe_processed=True)
            except ValueError:
                last = "answer was not JSON"
                if not idempotent:
                    raise GatewayError(f"{path}: {last}; not retried", maybe_processed=True)
            if attempt < attempts - 1:
                time.sleep(self.backoff * (2 ** attempt))
        raise GatewayError(f"{path}: failed after {attempts} attempts ({last})")

    def claim(self) -> Optional[Claim]:
        """Why: asks n8n for the next job; None means nothing to do (reason in last_empty_reason). A 500 means the
        server could not export the CV and already marked that row failed, so it is raised, never retried here.
        Claim is not idempotent, so it is retried only on connection errors before the request was sent.
        dry_run defaults to True when absent."""
        try:
            data = self._post("claim", {"worker_id": self.worker_id}, timeout=CLAIM_TIMEOUT_SECONDS, attempts=3,
                              retry_5xx=False, idempotent=False)
        except GatewayError as e:
            if e.maybe_processed:
                log.error("claim timed out or its answer was lost (%s); a row may now be stuck as claimed; "
                          "see evening summary", e)
            raise
        if not data.get("job"):
            self.last_empty_reason = str(data.get("reason") or "no reason given")
            return None
        return Claim(job=Job.from_gateway(data["job"]),
                     candidate=Candidate.from_gateway(data.get("candidate") or {}),
                     dry_run=data.get("dry_run", True) is not False)

    def report_result(self, job_id: str, status: str, note: str, screenshot_b64: Optional[str] = None) -> None:
        """Why: tells n8n what happened to the job; retried harder than other calls because losing it risks a double
        apply. The screenshot goes with the first attempt only, so retries stay small. A 409 (row already final)
        raises GatewayError with status_code 409."""
        if status not in RESULT_STATUSES:
            raise ValueError(f"unknown status {status}")
        payload = {"id": job_id, "status": status, "note": note[:500]}
        extra = {"screenshot_b64": screenshot_b64} if screenshot_b64 else None
        self._post("result", payload, timeout=60, attempts=5, first_try_extra=extra)

    def ask_llm(self, system: str, user: str, schema: dict) -> dict:
        """Why: model-agnostic JSON answer through the gateway's router; raises GatewayError when the model call
        failed (status_code 429 when the gateway's daily LLM cap is reached; that is not retried)."""
        data = self._post("llm", {"role": "fast", "system": system, "user": user, "schema": schema,
                                  "max_tokens": 1500}, timeout=90, attempts=2, retry_429=False)
        if not data.get("ok"):
            raise GatewayError(f"llm: {data.get('error') or 'not ok'}")
        return data.get("data") or {}
