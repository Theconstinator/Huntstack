#!/usr/bin/env python3
"""Upload the built Huntstack workflows to an n8n instance and wire their ids.

WHY: One command replaces hand-importing eight workflows and copying ids between them. Workflows call each
     other by id, so ids must exist before the build: pass 1 creates placeholders, pass 2 builds and uploads.
UPSTREAM: n8n/build.py (builder functions), n8n/config.json + n8n/config.local.json (ids), env N8N_URL and
          N8N_API_KEY (or n8n_url in config.local.json; the key is never stored), n8n/n8n_api_client.py.
DOWNSTREAM: n8n/config.local.json (workflow and credential ids), n8n/workflows/*.json (rebuilt), the n8n instance.

Usage: python3 n8n/deploy.py [--only key,key] [--dry-run] [--no-publish] [--publish-smoke]
"""
import argparse
import getpass
import json
import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build  # noqa: E402  (builder functions double as the workflow registry)
from n8n_api_client import TRIAL_MESSAGE, N8nApi, N8nApiError  # noqa: E402
from workflow_building_blocks import load_config, nid  # noqa: E402

LOCAL = HERE / "config.local.json"
PLACEHOLDER_NODE_NAME = "Manual Trigger"
# config credential key -> n8n credential type, when the type is not the key itself
TYPE_OVERRIDES = {"workerGatewayHeaderAuth": "httpHeaderAuth", "setupHeaderAuth": "httpHeaderAuth"}
PROVIDER_KEYS = {"anthropicApi", "openAiApi", "openRouterApi", "googlePalmApi"}
HEADER_NAMES = {"workerGatewayHeaderAuth": "X-Huntstack-Key", "setupHeaderAuth": "X-Huntstack-Setup-Key"}


def read_local():
    """Why: config.local.json may not exist yet; deploy creates it."""
    return json.loads(LOCAL.read_text()) if LOCAL.exists() else {}


def write_local(local):
    """Why: ids are saved right away so a failed run can resume; contains no secrets."""
    LOCAL.write_text(json.dumps(local, indent=2, ensure_ascii=False) + "\n")


def workflow_names(keys):
    """Why: key -> workflow name, taken from the builders so names are never duplicated here."""
    return {key: build.WORKFLOWS[key]().name for key in keys}


def setup_credential_missing():
    """Why: the setup workflow cannot be built without its header-auth credential (its webhooks would be open)."""
    return not load_config(LOCAL)["credentials"]["setupHeaderAuth"]["id"]


def selected_keys(only):
    """Why: --only limits the run but never changes dependency order."""
    keys = list(build.WORKFLOWS)
    if not only:
        return keys
    unknown = [k for k in only if k not in keys]
    if unknown:
        raise SystemExit(f"Unknown workflow key(s): {', '.join(unknown)}. Known: {', '.join(keys)}")
    return [k for k in keys if k in only]


def get_connection():
    """Why: URL from env or config.local.json; the API key from env or a hidden prompt, never from disk."""
    url = os.environ.get("N8N_URL") or read_local().get("n8n_url") or input("n8n URL: ").strip()
    key = os.environ.get("N8N_API_KEY") or getpass.getpass("n8n API key: ")
    return url, key


def trial_hint(err):
    """Why: 401 is a rejected key (or no API at all); 403 is the free trial; say which instead of showing a bare status."""
    if err.status == 401:
        return f"n8n rejected the API key: check it under Settings > n8n API. {TRIAL_MESSAGE} ({err})"
    return f"{TRIAL_MESSAGE} ({err})" if err.status == 403 else str(err)


def placeholder_node(workflow_name):
    """Why: a stable id lets a later run recognise a placeholder this tool created."""
    return {"id": nid(workflow_name, PLACEHOLDER_NODE_NAME), "name": PLACEHOLDER_NODE_NAME, "type": "n8n-nodes-base.manualTrigger",
            "typeVersion": 1, "position": [0, 0], "parameters": {}}


def is_ours(found, key):
    """Why: a workflow with our name is adopted only if one of its nodes has an id this tool generates; otherwise it is the owner's own workflow."""
    ours = {n["id"] for n in build.WORKFLOWS[key]().nodes} | {placeholder_node(found["name"])["id"]}
    return any(n.get("id") in ours for n in found.get("nodes", []))


def ensure_workflow_ids(api, keys, dry_run=False):
    """Why: pass 1. Every workflow needs an id before the build; reuse our own workflow of the same name or create a placeholder."""
    cfg, names, local = load_config(LOCAL), workflow_names(keys), read_local()
    ids = {}
    for key in keys:
        known = cfg["workflows"].get(key, "")
        if known:
            ids[key] = known
            continue
        if dry_run:
            print(f"[plan] find or create '{names[key]}' ({key}) to get its id")
            continue
        found = [w for w in api.list_workflows(names[key]) if w.get("name") == names[key] and is_ours(w, key)]
        if found:
            ids[key] = found[0]["id"]
            print(f"found   {key}: {ids[key]}")
        else:
            created = api.create_workflow({"name": names[key], "nodes": [placeholder_node(names[key])], "connections": {},
                                           "settings": {"executionOrder": "v1"}})
            ids[key] = created["id"]
            print(f"created {key}: {ids[key]}")
        local.setdefault("workflows", {})[key] = ids[key]
        write_local(local)
    return ids


def run_build():
    """Why: pass 2 build in a fresh process, so config.local.json ids are read at import time."""
    subprocess.run([sys.executable, str(HERE / "build.py")], check=True, stdout=subprocess.DEVNULL)


def built_workflows():
    """Why: name -> built JSON, so file names are not duplicated here."""
    out = {}
    for path in (HERE / "workflows").glob("*.json"):
        wf = json.loads(path.read_text())
        out[wf["name"]] = wf
    return out


def should_publish(key, publish_smoke):
    """Why: setup.py publishes the setup workflow only while it needs the webhooks, and smoke_test only on request."""
    return key != "setup" and (key != "smoke_test" or publish_smoke)


def upload_workflows(api, keys, ids, publish=True, publish_smoke=False):
    """Why: pass 2. PUT each built workflow in dependency order, then publish the ones that should run."""
    names, built = workflow_names(keys), built_workflows()
    for key in keys:
        api.update_workflow(ids[key], built[names[key]])
        print(f"updated {key}")
    if not publish:
        return
    for key in keys:
        if not should_publish(key, publish_smoke):
            continue
        api.publish(ids[key])
        print(f"published {key}")


def find_credential_ids(api, choose=None, provider_key=None):
    """Why: maps credentials already created in n8n (OAuth ones are made in the UI) onto the config keys by type.
    An id already in config.local.json that still exists is kept; with several matches `choose(key, matches)` picks one (default: the configured name, else the first).
    With provider_key, only that LLM provider credential is bound, not every provider type."""
    local = read_local()
    existing = api.list_credentials()
    cfg = load_config(LOCAL)["credentials"]
    found = {}
    for key in cfg:
        if provider_key and key in PROVIDER_KEYS and key != provider_key:
            continue
        type_ = TYPE_OVERRIDES.get(key, key)
        wanted = cfg[key]["name"]
        matches = [c for c in existing if c.get("type") == type_]
        if type_ == "httpHeaderAuth":
            matches = [c for c in matches if c.get("name") == wanted]
        kept = [c for c in matches if c["id"] == local.get("credentials", {}).get(key, {}).get("id")]
        if kept:
            pick = kept[0]
        elif len(matches) > 1 and choose:
            pick = choose(key, matches)
        else:
            pick = next((c for c in matches if c.get("name") == wanted), matches[0] if matches else None)
        if pick:
            found[key] = {"id": pick["id"], "name": pick["name"]}
    if found:
        local.setdefault("credentials", {}).update(found)
        write_local(local)
    return found


def create_api_credential(api, kind, secret):
    """Why: creates an LLM-provider or header-auth credential and saves its id at once; the secret is never logged or saved."""
    name = load_config(LOCAL)["credentials"][kind]["name"]
    type_ = TYPE_OVERRIDES.get(kind, kind)
    data = {"name": HEADER_NAMES[kind], "value": secret} if kind in HEADER_NAMES else {"apiKey": secret}
    created = api.create_credential(name, type_, data)
    local = read_local()
    local.setdefault("credentials", {})[kind] = {"id": created["id"], "name": name}
    write_local(local)
    return created["id"]


def deploy(api, keys, dry_run=False, publish=True, publish_smoke=False, require_setup=False):
    """Why: the whole two-pass flow behind one call. Without a setup credential the setup workflow is skipped (normal redeploys
    never need it); a caller that asked for it explicitly (require_setup) gets an error instead."""
    if "setup" in keys and setup_credential_missing():
        if require_setup:
            build.setup()  # raises SetupAuthMissing with the explanation
        print("note: skipping the setup workflow: no setup credential in config.local.json (only python3 setup.py needs it)")
        keys = [k for k in keys if k != "setup"]
    if dry_run:
        ensure_workflow_ids(api, keys, dry_run=True)
        print("[plan] python3 n8n/build.py")
        for key in keys:
            print(f"[plan] update {key}")
        for key in keys:
            if publish and should_publish(key, publish_smoke):
                print(f"[plan] publish {key}")
        return
    ids = ensure_workflow_ids(api, keys)
    run_build()
    upload_workflows(api, keys, {**load_config(LOCAL)["workflows"], **ids}, publish, publish_smoke)


def main(argv=None):
    p = argparse.ArgumentParser(description="Deploy Huntstack workflows to n8n.")
    p.add_argument("--only", help="comma-separated workflow keys")
    p.add_argument("--dry-run", action="store_true", help="print the plan, make no calls")
    p.add_argument("--no-publish", action="store_true")
    p.add_argument("--publish-smoke", action="store_true", help="also publish smoke_test")
    args = p.parse_args(argv)
    keys = selected_keys(args.only.split(",") if args.only else None)
    api = None if args.dry_run else N8nApi(*get_connection())
    try:
        deploy(api, keys, args.dry_run, not args.no_publish, args.publish_smoke, require_setup=bool(args.only and "setup" in keys))
    except N8nApiError as e:
        raise SystemExit(trial_hint(e))
    except build.SetupAuthMissing as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
