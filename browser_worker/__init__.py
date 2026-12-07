"""Why: marks browser_worker as a package so it runs as `python -m browser_worker.worker_main` from the repo root.

UPSTREAM: none. DOWNSTREAM: every module in this folder imports its siblings as `browser_worker.<module>`.
"""
