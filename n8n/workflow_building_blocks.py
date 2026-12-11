"""Node builders shared by every Huntstack workflow definition.

WHY: n8n workflow JSON is verbose and easy to get subtly wrong (node versions, credential shapes, error
     outputs). One function per node kind keeps the workflow definitions in build.py short and consistent.
UPSTREAM: n8n/config.json (empty template) merged with n8n/config.local.json (real sheet id, credential ids; gitignored), n8n/src/**/*.js (Code node bodies),
          n8n/src/prompts/*.md (inlined into code as __PROMPT_<NAME>__ constants).
DOWNSTREAM: n8n/build.py, which assembles workflows from these blocks and writes n8n/workflows/*.json.
"""
import json
import pathlib
import re
import uuid

ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT / "src"


def deep_merge(base, override):
    """Why: local values replace template values key by key, so config.local.json only lists what it sets."""
    for k, v in override.items():
        base[k] = deep_merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return base


def load_config(local_path=ROOT / "config.local.json"):
    """Why: the committed template has empty ids; the owner's real ids live in the gitignored config.local.json (or the file deploy.py passes)."""
    cfg = json.loads((ROOT / "config.json").read_text())
    local = pathlib.Path(local_path)
    return deep_merge(cfg, json.loads(local.read_text())) if local.exists() else cfg


CFG = load_config()

PROMPTS = {
    "__PROMPT_SCOUT__": "prompts/scout_extract_jobs_system.md",
    "__PROMPT_SCORE__": "prompts/score_job_fit_system.md",
    "__PROMPT_TAILOR__": "prompts/tailor_cv_and_letter_system.md",
    "__PROMPT_CRITIC__": "prompts/critic_check_application_system.md",
    "__PROMPT_TRIAGE__": "prompts/classify_application_email_system.md",
    "__PROMPT_SETUP_FACTS__": "prompts/setup_extract_fact_bank_system.md",
    "__PROMPT_SETUP_PLACEHOLDERS__": "prompts/setup_propose_cv_placeholders_system.md",
}


# Why: the n8n Cloud Code-node sandbox lacks these globals (a live run crashed on `new URL`), so the build rejects them
#      instead of letting a workflow fail in production; use the string helpers in shared/url_parts.js etc. instead.
SANDBOX_MISSING_GLOBALS = re.compile(
    r"new URL\(|\bURL\.|\bURLSearchParams\b|\bTextEncoder\b|\bTextDecoder\b|\batob\(|\bbtoa\(|"
    r"\bstructuredClone\(|\bfetch\(|\bsetTimeout\(|\bsetInterval\(|\brequire\(")


def check_sandbox_globals(body, name):
    """Why: fails the build, naming file and line, when a Code node body uses a global the n8n Cloud sandbox lacks (`//` lines are skipped)."""
    for n, line in enumerate(body.splitlines(), 1):
        m = SANDBOX_MISSING_GLOBALS.search(line)
        if m and not line.strip().startswith("//"):
            raise ValueError(f"{name}:{n}: `{m.group(0)}` is not available in the n8n Cloud Code sandbox")


def js_source(path):
    """Why: the file with `// @include shared/x.js` lines inlined, before prompts are substituted. Each file is sandbox-scanned on its own text, so errors carry its own line numbers and prompt prose is never read."""
    text = (SRC / path).read_text()
    check_sandbox_globals(text, f"src/{path}")
    return re.sub(r"^// @include (\S+)\s*$", lambda m: js_source(m.group(1)), text, flags=re.M)


def js(path):
    """Why: Code nodes cannot import modules, so includes are inlined at build time, then the sheet id, the sheet layout and prompts are filled in."""
    text = js_source(path).replace("__SHEET_ID__", CFG["sheet_id"])
    if "__SHEET_SCHEMA__" in text:
        text = text.replace("__SHEET_SCHEMA__", json.dumps(json.loads((ROOT / "sheet_schema.json").read_text())))
    for token, prompt in PROMPTS.items():
        text = text.replace(token, json.dumps((SRC / prompt).read_text()))
    return text


def switch_rule(expr, key):
    """Why: one Switch rule that sends items whose `expr` equals `key` to an output named `key`."""
    return {"conditions": {
        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
        "conditions": [{"id": f"rule-{key}", "leftValue": "={{ " + expr + " }}", "rightValue": key,
                        "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"},
        "renameOutput": True, "outputKey": key}


def nid(workflow, name):
    """Why: stable node ids keep rebuilt workflows diff-friendly; the "Huntstack " name prefix is not part of the id, so renaming a workflow keeps its node ids."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"huntstack/{workflow.removeprefix('Huntstack ')}/{name}"))


def cred(kind, node_type=None):
    """Why: a node without a configured credential is written without one instead of with a broken id.
    node_type is n8n's credential type when it differs from the config key (the worker gateway's header auth is an httpHeaderAuth)."""
    c = CFG["credentials"][kind]
    return {node_type or kind: {"id": c["id"], "name": c["name"]}} if c["id"] else None


def has_cred(kind):
    """Why: provider nodes without a credential are written disabled so the router still imports."""
    return bool(CFG["credentials"][kind]["id"])


class Workflow:
    """Why: collects nodes and connections so definitions read top to bottom like the flow itself."""

    def __init__(self, name, settings=None):
        self.name, self.nodes, self.conns = name, [], {}
        self.settings = {"executionOrder": "v1", "timezone": "Europe/Vienna", **(settings or {})}

    def add(self, name, type_, version, params, **extra):
        """Why: single place that builds a node dict with a stable id and a left-to-right position."""
        x, y = 260 * len(self.nodes), 300
        n = {"id": nid(self.name, name), "name": name, "type": type_, "typeVersion": version,
             "position": [x, y], "parameters": params}
        n.update({k: v for k, v in extra.items() if v is not None})
        self.nodes.append(n)
        return name

    def link(self, src, dst, out=0):
        """Why: connects one output of a node (out) to the next node's input."""
        outs = self.conns.setdefault(src, {"main": []})["main"]
        while len(outs) <= out:
            outs.append([])
        outs[out].append({"node": dst, "type": "main", "index": 0})

    def chain(self, *names):
        """Why: wires a straight line of nodes through their first outputs."""
        for a, b in zip(names, names[1:]):
            self.link(a, b)

    def json(self):
        """Why: the dict n8n imports as a workflow."""
        return {"name": self.name, "nodes": self.nodes, "connections": self.conns, "settings": self.settings}

    # ---- node kinds -------------------------------------------------------------------------------

    def code(self, name, path, per_item=False, **extra):
        """Why: Code node whose body is a src/ file with includes and prompts inlined."""
        p = {"jsCode": js(path)}
        if per_item:
            p["mode"] = "runOnceForEachItem"
        return self.add(name, "n8n-nodes-base.code", 2, p, **extra)

    def sheet_read(self, name, tab, filter_id_expr=None, range=None, **extra):
        """Why: reads a whole tab, or only the rows whose id column matches filter_id_expr, or only an A1 range (e.g. "A:B")."""
        p = {"operation": "read",
             "documentId": {"__rl": True, "value": CFG["sheet_id"], "mode": "id"},
             "sheetName": {"__rl": True, "value": tab, "mode": "name"}, "options": {}}
        if range:
            p["options"]["dataLocationOnSheet"] = {"values": {"rangeDefinition": "specifyRangeA1", "range": range}}
        if filter_id_expr:
            p["filtersUI"] = {"values": [{"lookupColumn": "id", "lookupValue": filter_id_expr}]}
        return self.add(name, "n8n-nodes-base.googleSheets", 4.5, p,
                        credentials=cred("googleSheetsOAuth2Api"), **extra)

    def sheet_write(self, name, tab, match_column=None, ignore_extra=False, **extra):
        """Why: rows are built in Code nodes, so writes auto-map item fields to column headers.
        ignore_extra (update mode only) drops item fields that are not columns (routing tags); appends always do."""
        p = {"operation": "appendOrUpdate" if match_column else "append",
             "documentId": {"__rl": True, "value": CFG["sheet_id"], "mode": "id"},
             "sheetName": {"__rl": True, "value": tab, "mode": "name"},
             "columns": {"mappingMode": "autoMapInputData", "value": {},
                         "matchingColumns": [match_column] if match_column else [], "schema": []},
             "options": {"handlingExtraData": "ignoreIt"} if (ignore_extra or not match_column) else {}}
        return self.add(name, "n8n-nodes-base.googleSheets", 4.5, p,
                        credentials=cred("googleSheetsOAuth2Api"), **extra)

    def http(self, name, method, url, cred_kind=None, body_expr=None, headers=None, response=None,
             batch_interval_ms=None, pagination=None, on_error="continueErrorOutput", raw_content_type=None, **extra):
        """Why: every external call goes through here, with an error output so one failure parks one job.
        pagination is n8n's own pagination option block, for list calls that return a next-page token.
        raw_content_type sends body_expr as a raw string with that Content-Type (Drive multipart upload) instead of JSON."""
        p = {"method": method, "url": url, "options": {"timeout": 180000}}
        if cred_kind:
            p.update({"authentication": "predefinedCredentialType", "nodeCredentialType": cred_kind})
        if body_expr and raw_content_type:
            p.update({"sendBody": True, "contentType": "raw", "rawContentType": raw_content_type, "body": body_expr})
        elif body_expr:
            p.update({"sendBody": True, "specifyBody": "json", "jsonBody": body_expr})
        if headers:
            p.update({"sendHeaders": True,
                      "headerParameters": {"parameters": [{"name": k, "value": v} for k, v in headers.items()]}})
        if response:
            p["options"]["response"] = {"response": {"responseFormat": response, "outputPropertyName": "data"}}
        if pagination:
            p["options"]["pagination"] = {"pagination": pagination}
        if batch_interval_ms:
            p["options"]["batching"] = {"batch": {"batchSize": 1, "batchInterval": batch_interval_ms}}
        return self.add(name, "n8n-nodes-base.httpRequest", 4.2, p,
                        credentials=cred(cred_kind) if cred_kind else None, onError=on_error, **extra)

    def is_true(self, name, expr):
        """Why: IF node that routes on one boolean expression (true -> output 0, false -> output 1)."""
        return self.add(name, "n8n-nodes-base.if", 2.2, {
            "conditions": {
                "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                "conditions": [{"id": nid(self.name, name + "/cond"), "leftValue": "={{ " + expr + " }}",
                                "rightValue": "", "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                "combinator": "and"},
            "options": {}})

    def route(self, name, field, keys):
        """Why: Switch that sends each item to the output named by its `field`, so every kind of write is its
        own branch that ends separately (no rejoin). Output i is keys[i]; unmatched items are dropped."""
        return self.add(name, "n8n-nodes-base.switch", 3.2, {
            "rules": {"values": [switch_rule(f"$json.{field}", k) for k in keys]}, "options": {}})

    def call_workflow(self, name, workflow_key, per_item=False, **extra):
        """Why: runs a sub-workflow. per_item=True starts one sub-run per item, so a sub-workflow with
        branches (like the LLM Router's error and retry paths) returns every item, not just the last branch."""
        params = {"workflowId": {"__rl": True, "value": CFG["workflows"][workflow_key], "mode": "id"},
                  "options": {"waitForSubWorkflow": True}}
        if per_item:
            params["mode"] = "each"
        return self.add(name, "n8n-nodes-base.executeWorkflow", 1.2, params, **extra)

    def webhook(self, name, path, cred_kind="workerGatewayHeaderAuth"):
        """Why: authenticated POST endpoint whose answer is sent by a Respond to Webhook node. cred_kind is the config key of the
        header-auth credential (worker gateway or setup); until it exists the node has none and n8n refuses to activate it (fails closed)."""
        return self.add(name, "n8n-nodes-base.webhook", 2,
                        {"httpMethod": "POST", "path": path, "authentication": "headerAuth",
                         "responseMode": "responseNode", "options": {}},
                        credentials=cred(cred_kind, "httpHeaderAuth"))

    def respond(self, name, body_expr, code=200, **extra):
        """Why: sends the JSON answer of a webhook. code may be a number or an n8n expression (`={{ $json.code }}`)."""
        return self.add(name, "n8n-nodes-base.respondToWebhook", 1.1,
                        {"respondWith": "json", "responseBody": body_expr, "options": {"responseCode": code}}, **extra)

    def drive_upload(self, name, file_name_expr, folder_id_expr, **extra):
        """Why: uploads the binary field `data` of the incoming item into a Drive folder."""
        return self.add(name, "n8n-nodes-base.googleDrive", 3,
                        {"resource": "file", "operation": "upload", "inputDataFieldName": "data", "name": file_name_expr,
                         "driveId": {"__rl": True, "mode": "list", "value": "My Drive"},
                         "folderId": {"__rl": True, "mode": "id", "value": folder_id_expr}, "options": {}},
                        credentials=cred("googleDriveOAuth2Api"), **extra)

    def start(self):
        """Why: entry point of a sub-workflow; passes the caller's items through unchanged."""
        return self.add("Start", "n8n-nodes-base.executeWorkflowTrigger", 1.1, {"inputSource": "passthrough"})
