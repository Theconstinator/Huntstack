"""Why: picks the adapter for a job from the apply URL's host (channel labels can be stale), and names it for the
per-channel submit switch.

UPSTREAM: worker_types.Job. DOWNSTREAM: worker_main.py calls adapter_for_job(job).run(ctx) and matches adapter_name(job)
          against HUNTSTACK_SUBMIT_CHANNELS.
"""
from __future__ import annotations

from urllib.parse import urlparse

from browser_worker.adapters import generic_form_filler, karriere_at_form, personio_form
from browser_worker.worker_types import Job


def adapter_for_job(job: Job):
    """Why: returns the module whose run(ctx) handles this job; unknown ATS fall back to the generic filler."""
    host = (urlparse(job.apply_url or job.url).hostname or "").lower()
    if host.endswith("karriere.at"):
        return karriere_at_form
    if "personio." in host:
        return personio_form
    return generic_form_filler


# Why: the names HUNTSTACK_SUBMIT_CHANNELS in browser_worker/.env uses to enable real submits per adapter.
ADAPTER_NAMES = {karriere_at_form: "karriere_at", personio_form: "personio", generic_form_filler: "generic"}


def adapter_name(job: Job) -> str:
    """Why: the short name of the adapter that will run this job ('karriere_at', 'personio' or 'generic')."""
    return ADAPTER_NAMES[adapter_for_job(job)]
