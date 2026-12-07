#!/usr/bin/env python3
"""One-command setup wizard: connects n8n, Google and an LLM, creates the Sheet and CV documents, deploys and checks everything.

WHY: Setting up by hand means eight imports, credential clicks and a Sheet built from a schema. This asks plain questions,
     remembers finished steps in private/setup_state.json, and never repeats a step that creates files.
UPSTREAM: n8n/deploy.py and n8n/n8n_api_client.py (n8n API), n8n/sheet_schema.json (questions), n8n/model_presets.json
          (models), the "Huntstack setup" webhooks (build.py setup workflow), browser_worker/.env.example.
DOWNSTREAM: private/setup_state.json and private/setup_answers.json (git-ignored, mode 600), n8n/config.local.json (ids only),
            browser_worker/.env (gateway key), the n8n instance, a Google Sheet and Drive files.

Usage: python3 setup.py [--restart-step NAME]
"""
import argparse
import base64
import getpass
import hashlib
import json
import mimetypes
import os
import pathlib
import re
import secrets
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "n8n"))

import deploy  # noqa: E402
from n8n_api_client import N8nApi, N8nApiError  # noqa: E402

PRIVATE = ROOT / "private"
WORKER_DIR = ROOT / "browser_worker"
SCHEMA = json.loads((ROOT / "n8n" / "sheet_schema.json").read_text())
PRESETS = json.loads((ROOT / "n8n" / "model_presets.json").read_text())
PROVIDERS = {"anthropic": "anthropicApi", "openai": "openAiApi", "openrouter": "openRouterApi", "gemini": "googlePalmApi"}
GOOGLE_CREDENTIALS = {"googleSheetsOAuth2Api": "Google Sheets OAuth2 API", "googleDriveOAuth2Api": "Google Drive OAuth2 API",
                      "googleDocsOAuth2Api": "Google Docs OAuth2 API", "gmailOAuth2": "Gmail OAuth2 API"}
VARIANT_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
DOC_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,}$")
LONG_CALL_SECONDS = 300
BIG_FILE_BYTES = 10 * 1024 * 1024
# The questions, in the order they are asked; every schema key with asked_in_setup true must be listed here (a test checks).
SCREENS = [("About you", ["contact_first_name", "contact_last_name", "contact_email", "contact_phone", "contact_city",
                          "contact_postcode", "contact_country", "contact_linkedin", "contact_salary_expectation",
                          "contact_notice_period", "contact_work_permit", "contact_german_level", "contact_citizenship",
                          "contact_available_from", "candidate_name", "notify_email", "error_report_email"]),
           ("Search", ["allowed_cities", "excluded_companies", "excluded_keywords"]),
           ("Limits", ["daily_cap", "run_cap", "fit_floor", "cost_cap_per_app"])]
# Request-id names each step owns, forgotten by --restart-step.
STEP_REQUESTS = {"create_sheet": ("create_sheet",), "cvs": ("ingest_cv", "build_")}
WEBHOOK_STEPS = ("create_sheet", "cvs", "full_deploy")
STEPS = ["connections", "google", "setup_workflow", "questions", "create_sheet", "cvs", "full_deploy", "worker", "finish"]
# State keys each step owns, cleared by --restart-step so the step really runs again.
STEP_STATE = {"connections": ["credential_ids", "provider"], "create_sheet": ["sheet_id", "folder_id"],
              "cvs": ["cvs", "cvs_collected", "extra_facts", "fact_bank_doc", "templates"]}


class SetupError(RuntimeError):
    """Why: one error type for anything the wizard can explain to the owner and stop on."""


# ---- small helpers ---------------------------------------------------------------------------------

def ask(label, default="", required=False):
    """Why: a plain question; Enter keeps the default in brackets, and a required answer is asked again until given."""
    while True:
        answer = input(f"{label}{f' [{default}]' if default else ''}: ").strip() or default
        if answer or not required:
            return answer
        print("This one is required.")


def ask_secret(label):
    """Why: keys are typed hidden and asked again if empty."""
    while True:
        value = getpass.getpass(f"{label}: ").strip()
        if value:
            return value
        print("Nothing entered.")


def confirm(question, default=False):
    """Why: yes/no with a visible default."""
    answer = input(f"{question} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    return default if not answer else answer.startswith("y")


def slug(text):
    """Why: karriere.at search URLs use lowercase ASCII words joined by hyphens (Wien, Graz, 'Data Analyst', Müller -> mueller)."""
    text = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def split_list(text):
    """Why: roles and cities are typed as comma-separated lists."""
    return [part.strip() for part in text.split(",") if part.strip()]


def karriere_sources(roles, cities):
    """Why: one karriere.at search page per role x city, the way the Sources tab expects them."""
    rows = []
    for role in split_list(roles):
        for city in split_list(cities):
            rows.append({"url": f"https://www.karriere.at/jobs/{slug(role)}/{slug(city)}",
                         "note": f"Search: {role}, {city}", "active": "TRUE"})
    return rows


def suggest_variant(file_name):
    """Why: a valid default variant name from a file name ("My CV 2024.docx" -> my_cv_2024)."""
    name = re.sub(r"[^a-z0-9]+", "_", pathlib.Path(file_name).stem.lower()).strip("_")
    if not name or not name[0].isalpha():
        name = "cv_" + name
    return name[:30].rstrip("_") or "cv"


def doc_id_from(text):
    """Why: accepts a Google Docs link or a bare id; returns '' when it is neither."""
    match = re.search(r"/document/d/([A-Za-z0-9_-]+)", text)
    if match:
        return match.group(1)
    return text if DOC_ID_PATTERN.match(text) else ""


def content_hash(request):
    """Why: part of an ingest request id, so retrying a variant with a different file or Doc is a new request, not the old upload."""
    source = request.get("data_base64") or request.get("google_doc_id", "")
    return hashlib.sha256(source.encode()).hexdigest()[:12]


def doc_link(doc_id):
    """Why: the owner reviews these documents by hand."""
    return f"https://docs.google.com/document/d/{doc_id}/edit"


def schema_entries():
    """Why: every fixed Settings and Profile key from the schema as {key: (tab, entry)}."""
    return {k["key"]: (t["name"], k) for t in SCHEMA["tabs"] if t["name"] in ("Settings", "Profile") for k in t["keys"] if "pattern" not in k}


# ---- state files -----------------------------------------------------------------------------------

def read_json(path):
    """Why: missing file means a fresh start."""
    return json.loads(path.read_text()) if path.exists() else {}


def write_owner_only(path, text):
    """Why: files with keys or personal data are written whole or not at all, readable by the owner only (temp file, fsync, rename)."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_private(path, data):
    """Why: state and answers hold keys and personal data: owner-only folder and file, inside the git-ignored private/ folder."""
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    os.chmod(PRIVATE, 0o700)
    write_owner_only(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def state_path():
    """Why: a function, not a constant, so tests can point PRIVATE at a temp folder."""
    return PRIVATE / "setup_state.json"


def answers_path():
    """Why: the owner's answers, kept apart from progress so a step can be redone without asking everything again."""
    return PRIVATE / "setup_answers.json"


def check_url(url):
    """Why: the API key and gateway keys travel to this address, so it must be https (plain http only for a local n8n)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1")):
        return url
    raise SetupError("The n8n URL must start with https:// (http:// is only accepted for localhost).")


# ---- the wizard ------------------------------------------------------------------------------------

class Wizard:
    """Why: holds the saved state, the n8n API connection and the step methods; every finished step is saved at once."""

    def __init__(self):
        self.state = read_json(state_path())
        self.state.setdefault("done", [])
        self.api = None

    def save(self):
        """Why: every change to the state reaches disk at once, so a crash loses nothing that was already done."""
        write_private(state_path(), self.state)

    def finish_step(self, name):
        """Why: a step counts as done only after it returned without error."""
        if name not in self.state["done"]:
            self.state["done"].append(name)
        self.save()

    def request_id(self, name):
        """Why: one id per create action, saved before the call and reused on retry, so the server can drop a repeated request."""
        ids = self.state.setdefault("request_ids", {})
        if name not in ids:
            ids[name] = secrets.token_urlsafe(16)
            self.save()
        return ids[name]

    def setup_workflow_id(self):
        """Why: the id deploy.py saved for the setup workflow, or '' before it exists."""
        return deploy.load_config(deploy.LOCAL)["workflows"].get("setup", "")

    # -- n8n access
    def connect(self):
        """Why: the API key is asked on every run that needs n8n and is never written anywhere; a trial account stops the wizard."""
        if self.api:
            return
        if not self.state.get("n8n_url"):
            self.state["n8n_url"] = check_url(ask("n8n URL (for example https://yourname.app.n8n.cloud)", required=True).rstrip("/"))
            self.save()
        key = os.environ.get("N8N_API_KEY") or ask_secret("n8n API key (n8n Settings > n8n API)")
        api = N8nApi(self.state["n8n_url"], key)
        try:
            api.list_workflows()
        except N8nApiError as e:
            if e.status not in (401, 403):
                raise SetupError(f"Cannot use the n8n API at {self.state['n8n_url']}: {e}") from None
            raise SetupError(f"{deploy.trial_hint(e)}\nOptions: upgrade to a paid n8n Cloud plan or self-host n8n, then run this again.\n"
                             "Without the API: python3 n8n/build.py, import n8n/workflows/*.json by hand and fill the Sheet "
                             "per n8n/sheet_schema.json.") from None
        self.api = api
        local = deploy.read_local()
        local["n8n_url"] = self.state["n8n_url"]
        deploy.write_local(local)

    def call_setup(self, action, body, timeout=60):
        """Why: one POST to a setup webhook with the setup key header (not the worker gateway key); the key is never printed."""
        url = f"{self.state['n8n_url']}/webhook/huntstack-setup/{action}"
        request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
            "Content-Type": "application/json", "X-Huntstack-Setup-Key": self.state["setup_key"]})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as e:
            raw = e.read()
        except urllib.error.URLError as e:
            raise SetupError(f"{action}: cannot reach n8n ({e.reason})") from None
        except TimeoutError:
            raise SetupError(f"{action}: no answer within {timeout} seconds") from None
        try:
            result = json.loads(raw)
        except ValueError:
            raise SetupError(f"{action}: unexpected answer from n8n") from None
        if not isinstance(result, dict) or not result.get("ok"):
            raise SetupError(f"{action}: {result.get('error', 'failed') if isinstance(result, dict) else 'failed'}")
        return result

    def credential_exists(self, kind):
        """Why: a credential this wizard created earlier (id in state or config.local.json) must not be created twice."""
        known = self.state.get("credential_ids", {}).get(kind) or deploy.read_local().get("credentials", {}).get(kind, {}).get("id")
        return bool(known) and any(c["id"] == known for c in self.api.list_credentials())

    def ensure_credential(self, kind, secret):
        """Why: creates the credential unless it exists; deploy.py saves its id in config.local.json, and it is noted in the state too."""
        if not self.credential_exists(kind):
            self.state.setdefault("credential_ids", {})[kind] = deploy.create_api_credential(self.api, kind, secret())
            self.save()
            print(f"Created the {kind} credential in n8n.")

    def choose_credential(self, key, matches):
        """Why: when several credentials fit, the owner says which one to use."""
        print(f"Several n8n credentials fit {GOOGLE_CREDENTIALS.get(key, key)}:")
        for i, c in enumerate(matches, 1):
            print(f"  {i}) {c['name']} (id {c['id']})")
        while True:
            answer = ask("Which one", "1")
            if answer.isdigit() and 0 < int(answer) <= len(matches):
                return matches[int(answer) - 1]

    # -- step 1
    def step_connections(self):
        """Why: n8n connection, the LLM provider credential, and two separate keys: setup webhooks and the browser worker gateway."""
        self.connect()
        print("\n== 1. Connections ==")
        if not self.state.get("provider"):
            names = list(PROVIDERS)
            print("LLM provider: " + ", ".join(f"{i + 1}) {n}" for i, n in enumerate(names)))
            while True:
                choice = ask("Provider", "anthropic").lower()
                choice = names[int(choice) - 1] if choice.isdigit() and 0 < int(choice) <= len(names) else choice
                if choice in PROVIDERS:
                    break
                print("Pick one of the listed providers.")
            self.state["provider"] = choice
            self.save()
        provider = self.state["provider"]
        self.ensure_credential(PROVIDERS[provider], lambda: ask_secret(f"{provider} API key"))
        for kind, state_key in (("workerGatewayHeaderAuth", "gateway_key"), ("setupHeaderAuth", "setup_key")):
            if state_key not in self.state:
                self.state[state_key] = secrets.token_urlsafe(32)
                self.save()
            self.ensure_credential(kind, lambda: self.state[state_key])
        print("Keys for the setup webhooks and the worker gateway are kept only in private/setup_state.json.")

    # -- step 2
    def step_google(self):
        """Why: Google OAuth credentials can only be made by clicking Sign in with Google in n8n; wait until all four exist."""
        self.connect()
        print("\n== 2. Google ==")
        print("In n8n open Credentials > Create credential and make these four, clicking 'Sign in with Google' on each:")
        for label in GOOGLE_CREDENTIALS.values():
            print(f"  - {label}")
        print("Self-hosted n8n needs your own Google OAuth client first: https://docs.n8n.io/integrations/builtin/credentials/google/oauth-single-service/")
        if confirm("Open the n8n credentials page in your browser?", True):
            webbrowser.open(f"{self.state['n8n_url']}/home/credentials")
        while True:
            input("Press Enter when the four credentials exist... ")
            found = deploy.find_credential_ids(self.api, self.choose_credential, PROVIDERS[self.state["provider"]])
            missing = [label for key, label in GOOGLE_CREDENTIALS.items() if key not in found]
            if not missing:
                print("Found all four Google credentials.")
                return
            print("Still missing: " + ", ".join(missing))

    # -- step 3
    def open_setup_webhooks(self):
        """Why: publishes the setup workflow and waits until its webhook answers; the owner confirms the Google account it runs as."""
        self.connect()
        if not self.credential_exists("setupHeaderAuth"):
            raise SetupError("The 'Huntstack setup key' credential is missing in n8n: run python3 setup.py --restart-step connections")
        self.api.publish(self.setup_workflow_id())
        for attempt in range(10):
            try:
                result = self.call_setup("ping", {})
                break
            except SetupError as e:
                last = e
                print(f"Waiting for the webhook to start ({attempt + 1}/10)...")
                time.sleep(6)
        else:
            raise SetupError(f"The setup workflow does not answer: {last}")
        if not self.state.get("google_account_confirmed"):
            if not confirm(f"The Google files will be created in the account {result.get('email')}. Is that the right one?"):
                raise SetupError("Wrong Google account: sign in with the right one on the four Google credentials in n8n, "
                                 "then run python3 setup.py --restart-step google")
            self.state["google_account_confirmed"] = True
            self.save()

    def close_setup_webhooks(self):
        """Why: nobody should be able to reach the setup webhooks after setup; checks that n8n really switched the workflow off."""
        workflow_id = self.setup_workflow_id()
        if not workflow_id:
            return
        if self.api.is_active(workflow_id):
            self.api.unpublish(workflow_id)
        if self.api.is_active(workflow_id):
            raise SetupError("The setup workflow is still active: switch it off in n8n (Huntstack setup > Inactive).")

    def step_setup_workflow(self):
        """Why: deploys the setup workflow and the two it calls (error handler, LLM router), then opens its webhooks."""
        self.connect()
        print("\n== 3. Setup workflow ==")
        deploy.deploy(self.api, ["error_handler", "llm_router", "setup"], require_setup=True)
        self.open_setup_webhooks()
        print("Setup workflow answers.")

    # -- step 4
    def question_screens(self):
        """Why: SCREENS resolved against the schema: (screen title, [(tab, schema entry)])."""
        entries = schema_entries()
        return [(title, [entries[key] for key in keys]) for title, keys in SCREENS]

    def ask_screens(self):
        """Why: runs the screens and returns {settings, profile, target_roles}; defaults come from the schema or earlier answers."""
        answers = {"settings": {}, "profile": {}}
        for title, entries in self.question_screens():
            print(f"\n-- {title} --")
            for tab, entry in entries:
                key = entry["key"]
                default = entry["default"]
                if key in ("notify_email", "error_report_email"):
                    default = answers["profile"].get("contact_email", "")
                if key == "candidate_name":
                    default = f"{answers['profile'].get('contact_first_name', '')} {answers['profile'].get('contact_last_name', '')}".strip()
                print(f"{entry['description']}")
                answers["settings" if tab == "Settings" else "profile"][key] = ask(key, default, entry["required"])
            if title == "Search":
                print("Which job titles do you search for? Comma-separated, for example: data analyst, project manager.")
                answers["target_roles"] = ask("target roles", required=True)
        return answers

    def ask_sources(self, answers):
        """Why: builds the Sources rows from roles x cities, shows them, and lets the owner drop or add some."""
        rows = karriere_sources(answers["target_roles"], answers["settings"]["allowed_cities"])
        print("\nSearch pages that will be scanned:")
        for i, row in enumerate(rows, 1):
            print(f"  {i}. {row['url']}")
        drop = ask("Numbers to remove, comma-separated (Enter keeps all)")
        dropped = {int(n) for n in split_list(drop) if n.isdigit()}
        rows = [r for i, r in enumerate(rows, 1) if i not in dropped]
        while True:
            extra = ask("Add another search page URL (Enter when done)")
            if not extra:
                return rows
            rows.append({"url": extra, "note": "Added in setup", "active": "TRUE"})

    def step_questions(self):
        """Why: asks everything once, shows a summary, and saves the answers only after a yes."""
        print("\n== 4. Questions ==")
        print("Enter keeps the value in brackets. Dry run and paused stay TRUE; you switch them later.")
        while True:
            answers = self.ask_screens()
            answers["sources"] = self.ask_sources(answers)
            print("\nSummary:")
            for tab in ("settings", "profile"):
                for key, value in answers[tab].items():
                    print(f"  {key}: {value}")
            print(f"  target roles: {answers['target_roles']}")
            print(f"  search pages: {len(answers['sources'])}")
            if confirm("Write the Sheet with these answers?", True):
                break
        answers["settings"].update(dry_run="TRUE", paused="TRUE")
        write_private(answers_path(), answers)
        print(f"Answers saved in {answers_path()}")

    # -- step 5
    def step_create_sheet(self):
        """Why: creates the Sheet and Drive folder once; the ids are saved right away."""
        print("\n== 5. Google Sheet ==")
        answers = read_json(answers_path())
        models = PRESETS[self.state["provider"]]
        result = self.call_setup("create_sheet", {"settings": answers["settings"], "profile": answers["profile"],
                                                  "sources": answers["sources"], "models": models,
                                                  "request_id": self.request_id("create_sheet")}, 120)
        self.state.update(sheet_id=result["sheet_id"], folder_id=result["folder_id"])
        self.save()
        local = deploy.read_local()
        local["sheet_id"] = result["sheet_id"]
        deploy.write_local(local)
        print(f"Sheet: https://docs.google.com/spreadsheets/d/{result['sheet_id']}/edit")
        print("Model ids and prices in its Models tab are starting points: check them against your provider's price list.")

    # -- step 6
    def ask_one_cv(self, taken):
        """Why: asks for one CV (file or Google Doc), returns the ingest request body, or None when the owner is done."""
        while True:
            source = ask("CV file (.docx or .pdf) or Google Doc link/id (Enter when finished)")
            if not source:
                return None
            path = pathlib.Path(source).expanduser()
            if path.is_file():
                if path.suffix.lower() not in (".docx", ".pdf"):
                    print("Only .docx and .pdf files are supported.")
                    continue
                if path.suffix.lower() == ".pdf":
                    print("Note: PDF layout is often lost when converting to a Google Doc; a .docx gives a better template.")
                if path.stat().st_size > BIG_FILE_BYTES and not confirm("This file is over 10 MB. Upload anyway?"):
                    continue
                body = {"file_name": path.name, "mime": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                        "data_base64": base64.b64encode(path.read_bytes()).decode()}
                suggestion = suggest_variant(path.name)
            elif doc_id_from(source):
                body, suggestion = {"google_doc_id": doc_id_from(source)}, "cv"
            else:
                print("That is neither an existing file nor a Google Doc link.")
                continue
            while True:
                variant = ask("Name for this CV variant (lowercase letters, digits, _; for example analyst)", suggestion)
                if not VARIANT_PATTERN.match(variant):
                    print("Use 1-30 characters: lowercase letters, digits and _, starting with a letter.")
                elif variant in taken:
                    print("That name is already used.")
                else:
                    return {"variant": variant, **body}

    def step_cvs(self):
        """Why: ingests CVs, builds the fact bank and the templates; each finished part is recorded so nothing is created twice."""
        print("\n== 6. CVs ==")
        state, answers = self.state, read_json(answers_path())
        body = {"sheet_id": state["sheet_id"], "folder_id": state["folder_id"]}
        state.setdefault("cvs", [])
        while not state.get("cvs_collected"):
            request = self.ask_one_cv({cv["variant"] for cv in state["cvs"]})
            if request is None and not state["cvs"]:
                print("At least one CV is needed.")
                continue
            if request is None:
                state["cvs_collected"] = True
                self.save()
                break
            print("Converting the CV to a Google Doc...")
            result = self.call_setup("ingest_cv", {**request, "folder_id": state["folder_id"],
                                                 "request_id": self.request_id(f"ingest_cv:{request['variant']}:{content_hash(request)}")}, LONG_CALL_SECONDS)
            state["cvs"].append({"variant": result["variant"], "doc_id": result["doc_id"]})
            self.save()
            print(f"Read {result.get('text_chars', '?')} characters from '{result['variant']}'.")
        if "extra_facts" not in state:
            print("Optional: other true facts that are not in your CVs (one per line, empty line to finish).")
            lines = []
            while (line := input("fact: ").strip()):
                lines.append(line)
            state["extra_facts"] = "\n".join(lines)
            self.save()
        if not state.get("fact_bank_doc"):
            print("Building the fact bank. This can take a few minutes.")
            result = self.call_setup("build_fact_bank", {**body, "cvs": state["cvs"], "extra_facts": state["extra_facts"],
                                                   "request_id": self.request_id("build_fact_bank")}, LONG_CALL_SECONDS)
            state["fact_bank_doc"] = result["fact_bank_doc"]
            self.save()
        if not state.get("templates"):
            print("Building the CV templates. This can take a few minutes.")
            result = self.call_setup("build_templates", {**body, "cvs": state["cvs"], "target_roles": answers.get("target_roles", ""),
                                                "request_id": self.request_id("build_templates")}, LONG_CALL_SECONDS)
            state["templates"] = result["templates"]
            self.save()
        print("\nReview these documents before going live:")
        print(f"  Fact bank (every claim in a CV or letter must come from here): {doc_link(state['fact_bank_doc'])}")
        for t in state["templates"]:
            print(f"  Template '{t['variant']}': {doc_link(t['template_doc'])}")
            if t.get("fallback"):
                print("    No placeholders could be placed automatically; check this template by hand.")
            if t.get("missing_spans"):
                print(f"    Parts not found in the CV text: {', '.join(map(str, t['missing_spans']))}")

    # -- step 7
    def step_full_deploy(self):
        """Why: deploys all workflows with the real Sheet id and schedules on (paused TRUE keeps them idle), then runs the smoke checks."""
        self.connect()
        print("\n== 7. Deploy everything ==")
        local = deploy.read_local()
        local["schedules_enabled"] = True
        deploy.write_local(local)
        deploy.deploy(self.api, list(deploy.build.WORKFLOWS))
        print("Running the smoke checks...")
        result = self.call_setup("smoke", {"sheet_id": self.state["sheet_id"]}, LONG_CALL_SECONDS)
        checks = result.get("checks", [])
        for check in checks:
            print(f"  [{'ok' if check.get('ok') else 'FAIL'}] {check.get('name')}: {check.get('detail', '')}")
        failed = [c.get("name") for c in checks if not c.get("ok")]
        if failed:
            raise SetupError(f"Smoke checks failed: {', '.join(map(str, failed))}. Fix them and run python3 setup.py again.")

    # -- step 8
    def step_worker(self):
        """Why: optional; writes browser_worker/.env with the gateway URL and key, every submit guard left off."""
        print("\n== 8. Browser worker (optional, Mac) ==")
        if not confirm("Set up the browser worker for web-form applications?"):
            return
        env_path = WORKER_DIR / ".env"
        if env_path.exists() and not confirm("browser_worker/.env exists. Overwrite it?"):
            return
        lines = []
        for line in (WORKER_DIR / ".env.example").read_text().splitlines():
            if line.startswith("HUNTSTACK_GATEWAY_URL="):
                line = f"HUNTSTACK_GATEWAY_URL={self.state['n8n_url']}/webhook"
            elif line.startswith("HUNTSTACK_GATEWAY_KEY="):
                line = f"HUNTSTACK_GATEWAY_KEY={self.state['gateway_key']}"
            lines.append(line)
        write_owner_only(env_path, "\n".join(lines) + "\n")
        print("Wrote browser_worker/.env (submit is off: HUNTSTACK_ALLOW_SUBMIT=no, no submit channels). Install and start it:")
        print("  cd browser_worker && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt")
        print("  .venv/bin/playwright install chromium")
        print("  cd .. && browser_worker/.venv/bin/python -m browser_worker.worker_main")
        print("To run it on a schedule see browser_worker/launchd/ and browser_worker/README.md.")

    # -- step 9
    def step_finish(self):
        """Why: switches the setup webhooks off (the workflow stays) and tells the owner how to go live."""
        self.connect()
        self.close_setup_webhooks()
        print("\n== Done ==")
        print(f"Sheet: https://docs.google.com/spreadsheets/d/{self.state['sheet_id']}/edit")
        print("The setup workflow is switched off (kept in n8n, not deleted).")
        print("Before going live:")
        print("  1. Review the fact bank and the CV templates, the Sources tab, the Models tab (ids and prices) and Settings.")
        print("  2. In Settings set paused to FALSE: the search then runs on its schedule. Keep dry_run TRUE (Gmail drafts only) until the drafts look right.")
        print("  3. The browser worker only submits when all three guards are on: dry_run FALSE in Settings, HUNTSTACK_ALLOW_SUBMIT=yes and the adapter in HUNTSTACK_SUBMIT_CHANNELS.")
        print(f"Progress and the keys are in {state_path()} (owner-only file; keep it private).")

    def run(self):
        """Why: runs every step that is not finished, in order; the setup webhooks are open only while this runs."""
        print(f"Setup progress is saved in {state_path()}")
        pending = [name for name in STEPS if name not in self.state["done"]]
        try:
            if "setup_workflow" not in pending and any(name in WEBHOOK_STEPS for name in pending):
                self.open_setup_webhooks()
            for name in STEPS:
                if name not in pending:
                    print(f"[skip] {name} is already done")
                    continue
                getattr(self, f"step_{name}")()
                self.finish_step(name)
        finally:
            try:
                if self.state.get("n8n_url") and self.setup_workflow_id():  # nothing to close before the first deploy
                    self.connect()
                    self.close_setup_webhooks()
            except (SetupError, N8nApiError) as e:
                print(f"Warning: could not confirm the setup workflow is off ({e}). Switch it off in n8n.")

    def restart_step(self, name):
        """Why: redoing a step on purpose; steps that create files warn about duplicates first."""
        if name in ("create_sheet", "cvs", "full_deploy"):
            print(f"Warning: redoing '{name}' creates new Google files or re-deploys; the old Sheet, Docs and folder stay in Drive as duplicates.")
        if name == "connections":
            print("Warning: this creates new n8n credentials; the old ones stay in n8n.")
        if not confirm(f"Redo '{name}'?"):
            raise SetupError("Nothing changed.")
        if name in self.state["done"]:
            self.state["done"].remove(name)
        for key in STEP_STATE.get(name, []):
            self.state.pop(key, None)
        ids = self.state.get("request_ids", {})
        for key in [k for k in ids if k.startswith(STEP_REQUESTS.get(name, ()))]:
            del ids[key]
        if name == "connections":
            local = deploy.read_local()
            for kind in (*PROVIDERS.values(), "workerGatewayHeaderAuth", "setupHeaderAuth"):
                local.get("credentials", {}).pop(kind, None)
            deploy.write_local(local)
        self.save()


def main(argv=None):
    """Why: command line entry; any SetupError or n8n API error ends with a plain message and the way to continue."""
    parser = argparse.ArgumentParser(description="Huntstack setup wizard.")
    parser.add_argument("--restart-step", choices=STEPS, help="redo one finished step (may create duplicate Google files)")
    args = parser.parse_args(argv)
    wizard = Wizard()
    try:
        if args.restart_step:
            wizard.restart_step(args.restart_step)
        wizard.run()
    except (SetupError, N8nApiError, deploy.build.SetupAuthMissing) as e:
        raise SystemExit(f"\nStopped: {e}\nRun python3 setup.py again to continue where it stopped.")
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nStopped. Run python3 setup.py again to continue.")


if __name__ == "__main__":
    main()
