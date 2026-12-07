"""Tests for the setup wizard (setup.py): no network, no real prompts, private/ and config.local.json redirected to a temp dir.

WHY: The wizard creates Google files and credentials, so resume, validation and secret handling are checked without touching any service.
UPSTREAM: setup.py, n8n/deploy.py, n8n/n8n_api_client.py.
DOWNSTREAM: none (run with python3 -m pytest -q tests).
"""
import importlib.util
import json
import pathlib
import stat
import sys
from unittest import mock

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "n8n"))
spec = importlib.util.spec_from_file_location("huntstack_setup", ROOT / "setup.py")
wizard_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wizard_module)
import deploy  # noqa: E402
from n8n_api_client import N8nApiError  # noqa: E402


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Why: every file the wizard writes lands in a temp dir."""
    monkeypatch.setattr(wizard_module, "PRIVATE", tmp_path / "private")
    monkeypatch.setattr(wizard_module, "WORKER_DIR", tmp_path / "worker")
    monkeypatch.setattr(deploy, "LOCAL", tmp_path / "config.local.json")
    monkeypatch.delenv("N8N_API_KEY", raising=False)
    return tmp_path


def scripted(monkeypatch, answers):
    """Why: answers input() by the start of the prompt; a list gives successive answers; anything unlisted is Enter."""
    seen = []

    def fake_input(prompt=""):
        seen.append(prompt)
        for start, value in answers.items():
            if prompt.startswith(start):
                return value.pop(0) if isinstance(value, list) and value else ("" if isinstance(value, list) else value)
        return ""
    monkeypatch.setattr("builtins.input", fake_input)
    return seen


class FakeApi:
    def __init__(self):
        self.credentials = []
        self.unpublished, self.published = [], []

    def list_workflows(self, name=None):
        return []

    def list_credentials(self):
        return [{"id": f"cred{i + 1}", "name": c[0], "type": c[1]} for i, c in enumerate(self.credentials)]

    def create_credential(self, name, type_, data):
        self.credentials.append((name, type_, data))
        return {"id": f"cred{len(self.credentials)}"}

    def unpublish(self, wid):
        self.unpublished.append(wid)

    def publish(self, wid):
        self.published.append(wid)

    def is_active(self, wid):
        return wid in self.published and wid not in self.unpublished


def test_slug_and_sources_urls():
    assert wizard_module.slug("Wien") == "wien"
    assert wizard_module.slug("Klagenfurt am Wörthersee") == "klagenfurt-am-woerthersee"
    assert wizard_module.slug("Straße & Übung") == "strasse-uebung"
    rows = wizard_module.karriere_sources("Data Analyst, Projektmanager", "Wien, Mödling")
    assert [r["url"] for r in rows] == [
        "https://www.karriere.at/jobs/data-analyst/wien", "https://www.karriere.at/jobs/data-analyst/moedling",
        "https://www.karriere.at/jobs/projektmanager/wien", "https://www.karriere.at/jobs/projektmanager/moedling"]
    assert all(r["active"] == "TRUE" for r in rows)


def test_required_question_asks_again_and_default_is_kept(monkeypatch):
    monkeypatch.setattr("builtins.input", mock.Mock(side_effect=["", "", "x@example.com"]))
    assert wizard_module.ask("email", required=True) == "x@example.com"
    monkeypatch.setattr("builtins.input", mock.Mock(side_effect=[""]))
    assert wizard_module.ask("daily_cap", "10", True) == "10"


def test_schema_questions_cover_every_asked_key():
    asked = {k["key"] for t in wizard_module.SCHEMA["tabs"] if "keys" in t for k in t["keys"] if k["asked_in_setup"]}
    on_screens = {e["key"] for _, entries in Wizard().question_screens() for _, e in entries}
    assert asked == on_screens


def Wizard():
    return wizard_module.Wizard()


def test_defaults_applied_and_forced_values(sandbox, monkeypatch):
    scripted(monkeypatch, {"contact_first_name": "Ada", "contact_last_name": "Test", "contact_email": "ada@example.com",
                           "target roles": "Data Analyst", "Write the Sheet": "y", "Numbers to remove": "", "Add another": ""})
    w = Wizard()
    w.step_questions()
    saved = json.loads(wizard_module.answers_path().read_text())
    assert saved["settings"]["candidate_name"] == "Ada Test"
    assert saved["settings"]["notify_email"] == saved["settings"]["error_report_email"] == "ada@example.com"
    assert saved["settings"]["daily_cap"] == "10" and saved["settings"]["allowed_cities"] == "wien, vienna"
    assert saved["settings"]["dry_run"] == "TRUE" and saved["settings"]["paused"] == "TRUE"
    assert saved["sources"][0]["url"] == "https://www.karriere.at/jobs/data-analyst/wien"
    assert stat.S_IMODE(wizard_module.answers_path().stat().st_mode) == 0o600


def test_variant_validation(sandbox, monkeypatch, tmp_path):
    cv = tmp_path / "My CV 2024.docx"
    cv.write_bytes(b"fake")
    scripted(monkeypatch, {"CV file": [str(cv)], "Name for this CV": ["Bad Name", "taken", "analyst"]})
    request = Wizard().ask_one_cv({"taken"})
    assert request["variant"] == "analyst" and request["file_name"] == "My CV 2024.docx" and request["data_base64"]
    assert wizard_module.suggest_variant("My CV 2024.docx") == "my_cv_2024"
    assert wizard_module.suggest_variant("2024.docx").startswith("cv_")


def test_google_doc_link_is_accepted(sandbox, monkeypatch):
    link = "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit"
    scripted(monkeypatch, {"CV file": [link], "Name for this CV": ["writer"]})
    assert Wizard().ask_one_cv(set()) == {"variant": "writer", "google_doc_id": "1AbCdEfGhIjKlMnOpQrStUvWxYz"}


def test_resume_skips_finished_steps(sandbox):
    wizard_module.write_private(wizard_module.state_path(), {"done": wizard_module.STEPS[:-1], "n8n_url": "https://x.app.n8n.cloud"})
    w = Wizard()
    with mock.patch.object(wizard_module.Wizard, "step_finish") as finish, \
            mock.patch.object(wizard_module.Wizard, "step_create_sheet") as create, \
            mock.patch.object(wizard_module.Wizard, "connect"), mock.patch.object(wizard_module.Wizard, "setup_workflow_id", return_value="wf"), \
            mock.patch.object(wizard_module.Wizard, "close_setup_webhooks") as close:
        w.run()
    finish.assert_called_once()
    close.assert_called_once()
    create.assert_not_called()
    assert json.loads(wizard_module.state_path().read_text())["done"] == wizard_module.STEPS


def test_finished_cv_work_is_never_repeated(sandbox, monkeypatch):
    state = {"done": [], "sheet_id": "s" * 20, "folder_id": "f" * 20, "cvs": [{"variant": "analyst", "doc_id": "d" * 20}],
             "cvs_collected": True, "extra_facts": "", "fact_bank_doc": "fb" * 10,
             "templates": [{"variant": "analyst", "template_doc": "t" * 20, "fallback": False, "missing_spans": []}]}
    wizard_module.write_private(wizard_module.state_path(), state)
    w = Wizard()
    w.call_setup = mock.Mock()
    w.step_cvs()
    w.call_setup.assert_not_called()


def test_cv_step_records_each_part_as_it_finishes(sandbox, monkeypatch, tmp_path):
    wizard_module.write_private(wizard_module.state_path(), {"done": [], "sheet_id": "s" * 20, "folder_id": "f" * 20})
    wizard_module.write_private(wizard_module.answers_path(), {"target_roles": "analyst"})
    link = "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit"
    scripted(monkeypatch, {"CV file": [link, ""], "Name for this CV": ["analyst"], "fact": ["I speak German", ""]})
    w = Wizard()
    calls = []

    def fake(action, body, timeout=60):
        calls.append(action)
        return {"ingest_cv": {"ok": True, "variant": "analyst", "doc_id": "d" * 20, "text_chars": 5},
                "build_fact_bank": {"ok": True, "fact_bank_doc": "fb" * 10, "facts": 3},
                "build_templates": {"ok": True, "templates": [{"variant": "analyst", "template_doc": "t" * 20}]}}[action]
    w.call_setup = fake
    w.step_cvs()
    assert calls == ["ingest_cv", "build_fact_bank", "build_templates"]
    saved = json.loads(wizard_module.state_path().read_text())
    assert saved["extra_facts"] == "I speak German" and saved["fact_bank_doc"] and saved["templates"]


def test_trial_account_stops_with_explanation(sandbox, monkeypatch):
    scripted(monkeypatch, {"n8n URL": "https://x.app.n8n.cloud"})
    monkeypatch.setattr(wizard_module.getpass, "getpass", lambda prompt="": "key")
    api = mock.Mock()
    api.list_workflows.side_effect = N8nApiError(403, "forbidden")
    monkeypatch.setattr(wizard_module, "N8nApi", lambda url, key: api)
    with pytest.raises(wizard_module.SetupError) as err:
        Wizard().connect()
    assert "free trial" in str(err.value) and "self-host" in str(err.value)


def test_gateway_key_never_in_config_or_output(sandbox, monkeypatch, capsys):
    scripted(monkeypatch, {"Provider": "anthropic"})
    monkeypatch.setattr(wizard_module.getpass, "getpass", lambda prompt="": "sk-test-llm-secret")
    w = Wizard()
    w.state["n8n_url"] = "https://x.app.n8n.cloud"
    w.api = FakeApi()
    w.step_connections()
    key = w.state["gateway_key"]
    assert len(key) >= 32
    assert ("Huntstack worker gateway", "httpHeaderAuth", {"name": "X-Huntstack-Key", "value": key}) in w.api.credentials
    printed = capsys.readouterr().out
    assert key not in printed and "sk-test-llm-secret" not in printed
    for text in (deploy.LOCAL.read_text(), wizard_module.answers_path().read_text() if wizard_module.answers_path().exists() else ""):
        assert key not in text and "sk-test-llm-secret" not in text
    assert key in wizard_module.state_path().read_text()
    assert stat.S_IMODE(wizard_module.state_path().stat().st_mode) == 0o600


def test_worker_env_gets_key_but_submit_stays_off(sandbox, monkeypatch, capsys):
    (sandbox / "worker").mkdir()
    (sandbox / "worker" / ".env.example").write_text((ROOT / "browser_worker" / ".env.example").read_text())
    scripted(monkeypatch, {"Set up the browser worker": "y"})
    w = Wizard()
    w.state.update(n8n_url="https://x.app.n8n.cloud", gateway_key="K" * 43, setup_key="S" * 43)
    w.step_worker()
    env = (sandbox / "worker" / ".env").read_text()
    assert "HUNTSTACK_GATEWAY_URL=https://x.app.n8n.cloud/webhook" in env and "HUNTSTACK_GATEWAY_KEY=" + "K" * 43 in env
    assert "HUNTSTACK_ALLOW_SUBMIT=no" in env and "HUNTSTACK_SUBMIT_CHANNELS=\n" in env
    assert "K" * 43 not in capsys.readouterr().out
    assert "S" * 43 not in env


def test_restart_step_clears_its_state(sandbox, monkeypatch):
    wizard_module.write_private(wizard_module.state_path(), {"done": ["cvs", "create_sheet"], "sheet_id": "s", "fact_bank_doc": "x", "cvs": [1]})
    scripted(monkeypatch, {"Redo": "y"})
    w = Wizard()
    w.restart_step("cvs")
    assert "cvs" not in w.state["done"] and "fact_bank_doc" not in w.state and w.state["sheet_id"] == "s"


def test_setup_key_is_separate_and_credentials_are_not_created_twice(sandbox, monkeypatch):
    scripted(monkeypatch, {"Provider": "openai"})
    monkeypatch.setattr(wizard_module.getpass, "getpass", lambda prompt="": "sk-test")
    w = Wizard()
    w.state["n8n_url"] = "https://x.app.n8n.cloud"
    w.api = FakeApi()
    w.step_connections()
    w.step_connections()
    names = [c[0] for c in w.api.credentials]
    assert sorted(names) == ["Huntstack setup key", "Huntstack worker gateway", "OpenAI account"]
    assert w.state["setup_key"] != w.state["gateway_key"]
    header = [c[2] for c in w.api.credentials if c[0] == "Huntstack setup key"][0]
    assert header == {"name": "X-Huntstack-Setup-Key", "value": w.state["setup_key"]}
    saved = json.loads(deploy.LOCAL.read_text())["credentials"]
    assert {"setupHeaderAuth", "workerGatewayHeaderAuth", "openAiApi"} <= set(saved)
    assert w.state["setup_key"] not in deploy.LOCAL.read_text()


def test_setup_calls_use_setup_key_only(sandbox):
    w = Wizard()
    w.state.update(n8n_url="https://x.app.n8n.cloud", setup_key="S" * 43, gateway_key="G" * 43)
    response = mock.MagicMock()
    response.__enter__.return_value.read.return_value = b'{"ok": true, "email": "a@example.com"}'
    with mock.patch.object(wizard_module.urllib.request, "urlopen", return_value=response) as urlopen:
        assert w.call_setup("ping", {})["email"] == "a@example.com"
    request = urlopen.call_args[0][0]
    assert request.get_header("X-huntstack-setup-key") == "S" * 43 and request.get_header("X-huntstack-key") is None


def test_wrong_google_account_stops(sandbox, monkeypatch):
    scripted(monkeypatch, {"The Google files": "n"})
    w = Wizard()
    w.api = FakeApi()
    w.call_setup = lambda action, body, timeout=60: {"ok": True, "email": "someone@example.com"}
    with mock.patch.object(w, "setup_workflow_id", return_value="wf"), pytest.raises(wizard_module.SetupError):
        w.open_setup_webhooks()


def test_request_ids_are_valid_saved_and_reused(sandbox):
    w = Wizard()
    first = w.request_id("create_sheet")
    assert wizard_module.re.match(r"^[A-Za-z0-9_-]{16,64}$", first)
    assert Wizard().request_id("create_sheet") == first
    assert json.loads(wizard_module.state_path().read_text())["request_ids"]["create_sheet"] == first


def test_n8n_url_must_be_https_except_localhost():
    assert wizard_module.check_url("https://x.app.n8n.cloud") and wizard_module.check_url("http://localhost:5678")
    for bad in ("http://x.app.n8n.cloud", "ftp://x", "x.app.n8n.cloud"):
        with pytest.raises(wizard_module.SetupError):
            wizard_module.check_url(bad)


def test_failed_smoke_check_keeps_the_step_open(sandbox, monkeypatch):
    w = Wizard()
    w.state.update(n8n_url="https://x.app.n8n.cloud", sheet_id="s")
    w.api = FakeApi()
    w.call_setup = lambda action, body, timeout=60: {"ok": True, "checks": [{"name": "sheet", "ok": False, "detail": "x"}]}
    with mock.patch.object(deploy, "deploy") as full, pytest.raises(wizard_module.SetupError):
        w.step_full_deploy()
    assert json.loads(deploy.LOCAL.read_text())["schedules_enabled"] is True and full.called


def test_setup_workflow_must_be_off_at_the_end(sandbox):
    w = Wizard()
    w.api = FakeApi()
    w.api.published.append("wf")
    with mock.patch.object(w, "setup_workflow_id", return_value="wf"):
        w.close_setup_webhooks()
        assert w.api.unpublished == ["wf"]
        w.api.is_active = lambda wid: True
        with pytest.raises(wizard_module.SetupError):
            w.close_setup_webhooks()


def test_private_files_are_owner_only(sandbox):
    wizard_module.write_private(wizard_module.state_path(), {"a": 1})
    assert stat.S_IMODE(wizard_module.PRIVATE.stat().st_mode) == 0o700
    assert not list(wizard_module.PRIVATE.glob("*.tmp"))


def test_webhooks_are_closed_even_when_every_step_is_done(sandbox):
    wizard_module.write_private(wizard_module.state_path(), {"done": list(wizard_module.STEPS), "n8n_url": "https://x.app.n8n.cloud"})
    w = Wizard()
    with mock.patch.object(wizard_module.Wizard, "connect"), mock.patch.object(wizard_module.Wizard, "setup_workflow_id", return_value="wf"), \
            mock.patch.object(wizard_module.Wizard, "close_setup_webhooks") as close:
        w.run()
    close.assert_called_once()


def test_ingest_request_id_changes_with_the_file(sandbox):
    a = wizard_module.content_hash({"data_base64": "AAAA"})
    assert a != wizard_module.content_hash({"data_base64": "BBBB"})
    assert a == wizard_module.content_hash({"data_base64": "AAAA"})


def test_restart_forgets_the_request_ids_of_its_step(sandbox, monkeypatch):
    wizard_module.write_private(wizard_module.state_path(), {"done": ["cvs"], "request_ids": {"create_sheet": "x" * 16, "ingest_cv:a:1": "y" * 16, "build_templates": "z" * 16}})
    scripted(monkeypatch, {"Redo": "y"})
    w = Wizard()
    w.restart_step("cvs")
    assert w.state["request_ids"] == {"create_sheet": "x" * 16}


def test_stale_temp_file_does_not_block_a_write(sandbox):
    wizard_module.PRIVATE.mkdir()
    (wizard_module.PRIVATE / f"f.json.{wizard_module.os.getpid()}.tmp").write_text("old")
    wizard_module.write_owner_only(wizard_module.PRIVATE / "f.json", "new")
    assert (wizard_module.PRIVATE / "f.json").read_text() == "new"


def test_only_the_chosen_provider_credential_is_bound(sandbox):
    creds = [{"id": "1", "type": "anthropicApi", "name": "Anthropic account"}, {"id": "2", "type": "openAiApi", "name": "OpenAI account"}]
    found = deploy.find_credential_ids(mock.Mock(list_credentials=lambda: creds), provider_key="openAiApi")
    assert "openAiApi" in found and "anthropicApi" not in found


def test_missing_setup_credential_refuses_to_publish(sandbox):
    w = Wizard()
    w.api = FakeApi()
    with pytest.raises(wizard_module.SetupError):
        w.open_setup_webhooks()
    assert w.api.published == []


def test_nothing_is_asked_at_the_end_of_a_first_run_that_was_interrupted(sandbox, monkeypatch):
    monkeypatch.setattr("builtins.input", mock.Mock(side_effect=AssertionError("prompted")))
    w = Wizard()
    with mock.patch.object(wizard_module.Wizard, "step_connections", side_effect=KeyboardInterrupt), pytest.raises(KeyboardInterrupt):
        w.run()
