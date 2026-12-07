"""Small client for the n8n public API v1 (standard library only).

WHY: deploy.py needs a handful of calls (workflows, credentials); a thin class keeps HTTP details and
     error messages in one place and gives tests a single object to mock.
UPSTREAM: an n8n base URL and API key, passed in by n8n/deploy.py (env or prompt; never stored).
DOWNSTREAM: n8n/deploy.py.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

TRIAL_MESSAGE = "The n8n API is not available on the free trial; upgrade to Starter or self-host."
WORKFLOW_KEYS = ("name", "nodes", "connections", "settings")
SETTINGS_KEYS = ("executionOrder", "timezone", "errorWorkflow", "callerPolicy", "callerIds", "executionTimeout",
                 "saveDataErrorExecution", "saveDataSuccessExecution", "saveManualExecutions", "saveExecutionProgress")


class N8nApiError(RuntimeError):
    """Why: carries the HTTP status so callers can tell a missing API (401/403/404) from a bad request."""

    def __init__(self, status, message):
        super().__init__(f"n8n API error {status}: {message}")
        self.status = status


def workflow_body(wf):
    """Why: the API rejects extra keys, so send only name, nodes, connections and the allowed settings."""
    body = {k: wf[k] for k in WORKFLOW_KEYS if k in wf}
    body["settings"] = {k: v for k, v in wf.get("settings", {}).items() if k in SETTINGS_KEYS}
    return body


class N8nApi:
    """Why: one method per n8n endpoint deploy.py uses."""

    def __init__(self, base_url, api_key):
        self.base = base_url.rstrip("/") + "/api/v1"
        self._key = api_key

    def _request(self, method, path, query=None, body=None):
        """Why: single place for headers, JSON and error text; the key is only ever sent as a header."""
        url = self.base + path + ("?" + urllib.parse.urlencode(query) if query else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "X-N8N-API-KEY": self._key, "Accept": "application/json", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            try:
                detail = json.loads(detail).get("message", detail)
            except (ValueError, AttributeError):
                pass
            raise N8nApiError(e.code, detail) from None
        except urllib.error.URLError as e:
            raise N8nApiError(0, f"cannot reach {self.base}: {e.reason}") from None
        return json.loads(raw) if raw else {}

    def _list(self, path, query):
        """Why: follows nextCursor so lists are complete."""
        items, cursor = [], None
        while True:
            page = self._request("GET", path, {**query, **({"cursor": cursor} if cursor else {})})
            items += page.get("data", [])
            cursor = page.get("nextCursor")
            if not cursor:
                return items

    def list_workflows(self, name=None):
        return self._list("/workflows", {"limit": 250, **({"name": name} if name else {})})

    def create_workflow(self, wf):
        return self._request("POST", "/workflows", body=workflow_body(wf))

    def update_workflow(self, workflow_id, wf):
        return self._request("PUT", f"/workflows/{workflow_id}", body=workflow_body(wf))

    def _switch(self, workflow_id, new_path, old_path):
        """Why: newer n8n versions publish/unpublish, older ones activate/deactivate; try the new endpoint, fall back on 404 or 405."""
        try:
            return self._request("POST", f"/workflows/{workflow_id}/{new_path}")
        except N8nApiError as e:
            if e.status not in (404, 405):
                raise
            return self._request("POST", f"/workflows/{workflow_id}/{old_path}")

    def publish(self, workflow_id):
        return self._switch(workflow_id, "publish", "activate")

    def unpublish(self, workflow_id):
        return self._switch(workflow_id, "unpublish", "deactivate")

    def is_active(self, workflow_id):
        """Why: read back whether a workflow is really on, instead of trusting the publish call."""
        wf = self._request("GET", f"/workflows/{workflow_id}")
        return bool(wf.get("active") or wf.get("activeVersionId"))

    def list_credentials(self):
        return self._list("/credentials", {"limit": 250})

    def create_credential(self, name, type_, data):
        return self._request("POST", "/credentials", body={"name": name, "type": type_, "data": data})
