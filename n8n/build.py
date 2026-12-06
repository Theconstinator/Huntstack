#!/usr/bin/env python3
"""Build n8n workflow JSON from n8n/src/*.js and n8n/config.json.

Usage: python3 n8n/build.py
Writes n8n/workflows/*.json. Code nodes live in src/ as real .js files so they can be read and diffed.
Provider HTTP nodes whose credential id is empty in config.json are written disabled.
"""
import json
import pathlib
import uuid

ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT / "src"
OUT = ROOT / "workflows"
CFG = json.loads((ROOT / "config.json").read_text())


def js(path):
    return (SRC / path).read_text()


def nid(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "huntstack/" + name))


def cred(kind):
    c = CFG["credentials"][kind]
    return {kind: {"id": c["id"], "name": c["name"]}} if c["id"] else None


def has_cred(kind):
    return bool(CFG["credentials"][kind]["id"])


def node(name, type_, version, pos, params, **extra):
    n = {
        "id": nid(name),
        "name": name,
        "type": type_,
        "typeVersion": version,
        "position": list(pos),
        "parameters": params,
    }
    n.update({k: v for k, v in extra.items() if v is not None})
    return n


def code(name, pos, path, per_item=False, **extra):
    p = {"jsCode": js(path)}
    if per_item:
        p["mode"] = "runOnceForEachItem"
    return node(name, "n8n-nodes-base.code", 2, pos, p, **extra)


def sheet_read(name, pos, tab, **extra):
    return node(
        name, "n8n-nodes-base.googleSheets", 4.5, pos,
        {
            "operation": "read",
            "documentId": {"__rl": True, "value": CFG["sheet_id"], "mode": "id"},
            "sheetName": {"__rl": True, "value": tab, "mode": "name"},
            "options": {},
        },
        credentials=cred("googleSheetsOAuth2Api"), **extra,
    )


def sheet_append(name, pos, tab, **extra):
    return node(
        name, "n8n-nodes-base.googleSheets", 4.5, pos,
        {
            "operation": "append",
            "documentId": {"__rl": True, "value": CFG["sheet_id"], "mode": "id"},
            "sheetName": {"__rl": True, "value": tab, "mode": "name"},
            "columns": {"mappingMode": "autoMapInputData", "value": {}, "matchingColumns": [], "schema": []},
            "options": {"handlingExtraData": "ignoreIt"},
        },
        credentials=cred("googleSheetsOAuth2Api"), **extra,
    )


def http_llm(name, pos, cred_kind, headers=None):
    params = {
        "method": "POST",
        "url": "={{ $json.req.url }}",
        "authentication": "predefinedCredentialType",
        "nodeCredentialType": cred_kind,
        "sendBody": True,
        "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify($json.req.body) }}",
        "options": {"timeout": 180000},
    }
    if headers:
        params["sendHeaders"] = True
        params["headerParameters"] = {"parameters": [{"name": k, "value": v} for k, v in headers.items()]}
    return node(
        name, "n8n-nodes-base.httpRequest", 4.2, pos, params,
        credentials=cred(cred_kind),
        disabled=not has_cred(cred_kind),
        retryOnFail=True, maxTries=3, waitBetweenTries=5000,
        onError="continueErrorOutput",
    )


def link(conns, src, dst, out=0, inp=0):
    outs = conns.setdefault(src, {"main": []})["main"]
    while len(outs) <= out:
        outs.append([])
    outs[out].append({"node": dst, "type": "main", "index": inp})


def switch_rule(key):
    return {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
            "conditions": [{
                "id": nid("rule-" + key),
                "leftValue": "={{ $json.provider }}",
                "rightValue": key,
                "operator": {"type": "string", "operation": "equals"},
            }],
            "combinator": "and",
        },
        "renameOutput": True,
        "outputKey": key,
    }


PROVIDERS = [
    ("anthropic", "Anthropic", "anthropicApi", {"anthropic-version": "2023-06-01"}),
    ("openai", "OpenAI", "openAiApi", None),
    ("openrouter", "OpenRouter", "openRouterApi", None),
    ("gemini", "Gemini", "googlePalmApi", None),
]


def llm_router():
    nodes = [
        node("Start", "n8n-nodes-base.executeWorkflowTrigger", 1.1, (0, 300), {"inputSource": "passthrough"}),
        code("Build request", (220, 300), "router/build_request.js", per_item=True),
        node("Provider", "n8n-nodes-base.switch", 3.2, (440, 300), {
            "rules": {"values": [switch_rule(p[0]) for p in PROVIDERS]},
            "options": {"fallbackOutput": "extra", "renameFallbackOutput": "skip"},
        }),
    ]
    conns = {}
    link(conns, "Start", "Build request")
    link(conns, "Build request", "Provider")
    for i, (key, label, kind, headers) in enumerate(PROVIDERS):
        name = f"Call {label}"
        nodes.append(http_llm(name, (700, 60 + i * 160), kind, headers))
        link(conns, "Provider", name, out=i)
        link(conns, name, "Normalize", out=0)  # success
        link(conns, name, "Normalize", out=1)  # error output
    link(conns, "Provider", "Normalize", out=len(PROVIDERS))  # skip / unknown provider
    nodes += [
        code("Normalize", (960, 300), "router/normalize.js", per_item=True),
        code("Log row", (1180, 300), "router/log_row.js", per_item=True),
        sheet_append("Append to Log", (1400, 300), "Log", onError="continueRegularOutput"),
        code("Restore", (1620, 300), "router/restore.js", per_item=True),
        node("Retry?", "n8n-nodes-base.if", 2.2, (1840, 300), {
            "conditions": {
                "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                "conditions": [{
                    "id": nid("retry-cond"),
                    "leftValue": "={{ $json.retry }}",
                    "rightValue": "",
                    "operator": {"type": "boolean", "operation": "true", "singleValue": True},
                }],
                "combinator": "and",
            },
            "options": {},
        }),
        code("Return", (2060, 400), "router/return.js", per_item=True),
    ]
    link(conns, "Normalize", "Log row")
    link(conns, "Log row", "Append to Log")
    link(conns, "Append to Log", "Restore")
    link(conns, "Restore", "Retry?")
    link(conns, "Retry?", "Build request", out=0)
    link(conns, "Retry?", "Return", out=1)
    return {
        "name": "LLM Router",
        "nodes": nodes,
        "connections": conns,
        "settings": {"executionOrder": "v1", "callerPolicy": "workflowsFromSameOwner"},
    }


def smoke_test():
    nodes = [
        node("Run test", "n8n-nodes-base.manualTrigger", 1, (0, 300), {}),
        sheet_read("Read Settings", (220, 300), "Settings"),
        code("Settings object", (440, 300), "shared_settings.js"),
        sheet_read("Read Models", (660, 300), "Models", executeOnce=True),
        code("Build calls", (880, 300), "smoke/calls.js"),
        node("LLM Router", "n8n-nodes-base.executeWorkflow", 1.2, (1100, 300), {
            "workflowId": {"__rl": True, "value": CFG["workflows"]["llm_router"], "mode": "id"},
            "options": {"waitForSubWorkflow": True},
        }),
    ]
    conns = {}
    for a, b in [("Run test", "Read Settings"), ("Read Settings", "Settings object"),
                 ("Settings object", "Read Models"), ("Read Models", "Build calls"),
                 ("Build calls", "LLM Router")]:
        link(conns, a, b)
    return {"name": "Smoke test", "nodes": nodes, "connections": conns, "settings": {"executionOrder": "v1"}}


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for fname, wf in [("llm-router.json", llm_router()), ("smoke-test.json", smoke_test())]:
        (OUT / fname).write_text(json.dumps(wf, indent=2, ensure_ascii=False) + "\n")
        print("wrote", OUT / fname)
