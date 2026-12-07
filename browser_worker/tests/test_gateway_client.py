"""Why: checks the gateway client's contract handling (claim shapes, retries, error codes) against a fake server.

UPSTREAM: browser_worker.gateway_client with httpx.MockTransport. DOWNSTREAM: pytest.
"""
import json
import types

import httpx
import pytest

from browser_worker.adapters.generic_form_filler import complete_remaining_fields
from browser_worker.gateway_client import GatewayClient, GatewayError

JOB = {"id": "j1", "company": "Beispiel Firma GmbH", "title": "T", "url": "u", "apply_url": "a", "channel": "personio",
       "language": "de", "cover_letter": "x", "cv_file_name": "f.pdf", "cv_pdf_base64": "AA=="}


def client(handler):
    """Why: a GatewayClient whose HTTP goes to `handler` instead of the network, with no backoff waits."""
    return GatewayClient("https://gw.example.com/webhook", "k", "X-Huntstack-Key", "w",
                         httpx.Client(transport=httpx.MockTransport(handler)), backoff_seconds=0)


def test_claim_parses_unprefixed_candidate_and_sends_key():
    """Why: claim JSON maps onto Claim and the key header is sent."""
    seen = {}

    def handler(req):
        """Why: records the URL and key header the client sent."""
        seen["url"], seen["key"] = str(req.url), req.headers["X-Huntstack-Key"]
        return httpx.Response(200, json={"job": JOB, "candidate": {"first_name": "Max", "phone": "1"}, "dry_run": False})
    claim = client(handler).claim()
    assert seen["url"].endswith("/webhook/huntstack-worker/claim") and seen["key"] == "k"
    assert claim.candidate.first_name == "Max" and claim.candidate.email == "" and claim.dry_run is False


def test_claim_null_keeps_reason():
    """Why: an empty queue keeps the server's reason for the log."""
    c = client(lambda r: httpx.Response(200, json={"job": None, "reason": "paused"}))
    assert c.claim() is None and c.last_empty_reason == "paused"


def test_missing_dry_run_means_dry_run():
    """Why: a claim without dry_run never submits."""
    assert client(lambda r: httpx.Response(200, json={"job": JOB, "candidate": {}})).claim().dry_run is True


def test_claim_500_is_not_retried():
    """Why: a 500 on claim means the row was marked failed; retrying would skip nothing."""
    calls = []
    c = client(lambda r: calls.append(1) or httpx.Response(500))
    with pytest.raises(GatewayError) as e:
        c.claim()
    assert e.value.status_code == 500 and len(calls) == 1


def test_result_retries_5xx_then_succeeds():
    """Why: a flaky gateway must not lose a result."""
    codes = iter([502, 503, 200])
    client(lambda r: httpx.Response(next(codes), json={})).report_result("j1", "applied", "ok")


def test_result_409_fails_fast_and_bad_status_rejected():
    """Why: 409 (row already final) is not retried; unknown statuses never leave the worker."""
    calls = []
    c = client(lambda r: calls.append(1) or httpx.Response(409))
    with pytest.raises(GatewayError) as e:
        c.report_result("j1", "applied", "ok")
    assert e.value.status_code == 409 and len(calls) == 1
    with pytest.raises(ValueError):
        c.report_result("j1", "weird", "ok")


def test_llm_not_ok_raises():
    """Why: a failed model call must not look like an empty mapping."""
    with pytest.raises(GatewayError):
        client(lambda r: httpx.Response(200, json={"ok": False, "error": "x"})).ask_llm("s", "u", {})


def test_result_sends_screenshot_on_first_attempt_only():
    """Why: retries after a failed attempt stay small; the screenshot is also kept locally."""
    bodies, codes = [], iter([502, 200])

    def handler(req):
        """Why: records each body; first answer 502, then 200."""
        bodies.append(json.loads(req.content))
        return httpx.Response(next(codes), json={})
    client(handler).report_result("j1", "applied", "ok", "QUJD")
    assert [b.get("screenshot_b64") for b in bodies] == ["QUJD", None]


def test_llm_sends_fast_role_and_429_is_not_retried():
    """Why: the gateway accepts role fast only; a 429 (daily cap) must surface at once as needs_human material."""
    bodies = []

    def handler(req):
        """Why: records each body and answers like a gateway whose daily LLM cap is reached."""
        bodies.append(json.loads(req.content))
        return httpx.Response(429)
    with pytest.raises(GatewayError) as e:
        client(handler).ask_llm("s", "u", {})
    assert e.value.status_code == 429 and len(bodies) == 1
    assert bodies[0]["role"] == "fast" and bodies[0]["max_tokens"] == 1500


def test_llm_cap_gives_needs_human():
    """Why: the filler turns the gateway's daily LLM cap into needs_human with a clear note instead of a crash."""
    class CappedGateway:
        """Why: answers every LLM call like the gateway does once its daily cap is reached."""

        def ask_llm(self, system, user, schema):
            """Why: same signature as GatewayClient.ask_llm."""
            raise GatewayError("llm: HTTP 429", 429)

    field = {"idx": "0", "kind": "text", "label": "Name", "placeholder": "", "name": "n", "required": True,
             "options": [], "empty": True, "visible": True}
    page = types.SimpleNamespace(evaluate=lambda js, arg=None: [field])
    ctx = types.SimpleNamespace(page=page, gateway=CappedGateway(),
                                candidate=types.SimpleNamespace(available_keys=lambda: ["email"], first_name=""),
                                job=types.SimpleNamespace(cover_letter=""))
    outcome = complete_remaining_fields(ctx)
    assert outcome.status == "needs_human" and outcome.note == "llm daily cap reached"


def test_claim_read_timeout_is_not_retried_and_logs_stuck_row(caplog):
    """Why: the server may have locked a row before the answer was lost; a retry would lock a second one (N1)."""
    calls = []

    def handler(req):
        """Why: every attempt times out while reading the answer."""
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=req)
    with pytest.raises(GatewayError) as e:
        client(handler).claim()
    assert len(calls) == 1 and e.value.maybe_processed and e.value.status_code is None
    assert "may now be stuck as claimed" in caplog.text


def test_claim_non_json_answer_is_not_retried():
    """Why: a 2xx with a broken body may still have claimed a row (N1)."""
    calls = []
    c = client(lambda r: calls.append(1) or httpx.Response(200, content=b"<html>"))
    with pytest.raises(GatewayError) as e:
        c.claim()
    assert len(calls) == 1 and e.value.maybe_processed


def test_claim_retries_connect_error_and_uses_long_timeout():
    """Why: a request that never reached the server is safe to repeat; the claim may take over a minute (N1)."""
    seen = []

    def handler(req):
        """Why: first attempt cannot connect, the second answers with an empty queue."""
        seen.append(req.extensions["timeout"]["read"])
        if len(seen) == 1:
            raise httpx.ConnectError("refused", request=req)
        return httpx.Response(200, json={"job": None, "reason": "nothing queued"})
    assert client(handler).claim() is None and seen == [150, 150]


def test_result_read_timeout_is_still_retried():
    """Why: /result is idempotent on the server (409 once final), so only claim lost its retries."""
    calls = []

    def handler(req):
        """Why: first attempt times out, the second succeeds."""
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=req)
        return httpx.Response(200, json={})
    client(handler).report_result("j1", "applied", "ok")
    assert len(calls) == 2
