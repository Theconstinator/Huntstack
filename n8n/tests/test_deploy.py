"""Tests for n8n/deploy.py with a fake N8nApi; no network, config.local.json redirected to a temp dir."""
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import deploy  # noqa: E402
from n8n_api_client import N8nApiError, workflow_body  # noqa: E402


class FakeApi:
    def __init__(self, existing=None, creds=None, foreign=()):
        self.existing, self.creds, self.calls, self.n, self.foreign = existing or {}, creds or [], [], 0, set(foreign)

    def list_workflows(self, name=None):
        nodes = lambda n: [{"id": "someone-elses-node"}] if n in self.foreign else [{"id": deploy.placeholder_node(n)["id"]}]
        return [{"id": i, "name": n, "nodes": nodes(n)} for n, i in self.existing.items() if n == name]

    def create_workflow(self, wf):
        self.n += 1
        self.calls.append(("create", wf["name"], wf))
        return {"id": f"new{self.n}"}

    def update_workflow(self, wid, wf):
        self.calls.append(("update", wid))

    def publish(self, wid):
        self.calls.append(("publish", wid))

    def list_credentials(self):
        return self.creds


class DeployTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(deploy, "LOCAL", pathlib.Path(tmp.name) / "config.local.json")
        p.start()
        self.addCleanup(p.stop)
        # the builders read the setup credential from the shared config; give them one unless a test removes it
        cred = mock.patch.dict(deploy.build.CFG["credentials"]["setupHeaderAuth"], {"id": "cred-setup"})
        cred.start()
        self.addCleanup(cred.stop)
        self.names = deploy.workflow_names(deploy.build.WORKFLOWS)

    def run_deploy(self, api, setup_credential, **kwargs):
        """Why: runs deploy() end to end with the build and the built files faked; returns the update and publish calls."""
        local = {"credentials": {"setupHeaderAuth": {"id": setup_credential, "name": "Huntstack setup key"}}}
        deploy.LOCAL.write_text(json.dumps(local))
        built = {name: {"name": name} for name in self.names.values()}
        with mock.patch.object(deploy, "run_build"), mock.patch.object(deploy, "built_workflows", return_value=built), \
                mock.patch.dict(deploy.build.CFG["credentials"]["setupHeaderAuth"], {"id": setup_credential}):
            deploy.deploy(api, list(deploy.build.WORKFLOWS), **kwargs)
        return [c for c in api.calls if c[0] in ("update", "publish")]

    def test_without_setup_credential_setup_is_skipped_and_the_rest_deploys(self):
        api = FakeApi()
        calls = self.run_deploy(api, "")
        self.assertFalse([c for c in api.calls if c[0] == "create" and c[1] == self.names["setup"]])
        updated = [c[1] for c in calls if c[0] == "update"]
        self.assertEqual(len(updated), len(deploy.build.WORKFLOWS) - 1)

    def test_asking_for_setup_without_its_credential_fails(self):
        with self.assertRaises(deploy.build.SetupAuthMissing):
            self.run_deploy(FakeApi(), "", require_setup=True)

    def test_with_setup_credential_setup_is_built_but_never_published(self):
        api = FakeApi()
        calls = self.run_deploy(api, "cred-setup")
        setup_id = [c[2]["name"] for c in api.calls if c[0] == "create"].index(self.names["setup"]) + 1
        self.assertIn(("update", f"new{setup_id}"), calls)
        self.assertNotIn(("publish", f"new{setup_id}"), calls)

    def test_placeholder_creation_writes_ids(self):
        api = FakeApi()
        ids = deploy.ensure_workflow_ids(api, ["error_handler", "llm_router"])
        self.assertEqual(ids, {"error_handler": "new1", "llm_router": "new2"})
        saved = json.loads(deploy.LOCAL.read_text())
        self.assertEqual(saved["workflows"], ids)
        body = api.calls[0][2]
        self.assertEqual([n["type"] for n in body["nodes"]], ["n8n-nodes-base.manualTrigger"])

    def test_existing_workflow_reused_and_other_keys_kept(self):
        deploy.LOCAL.write_text(json.dumps({"sheet_id": "abc"}))
        api = FakeApi({self.names["llm_router"]: "42"})
        ids = deploy.ensure_workflow_ids(api, ["llm_router"])
        self.assertEqual(ids["llm_router"], "42")
        self.assertEqual(api.calls, [])
        saved = json.loads(deploy.LOCAL.read_text())
        self.assertEqual(saved["sheet_id"], "abc")
        self.assertEqual(saved["workflows"]["llm_router"], "42")

    def test_settings_keys_stripped(self):
        body = workflow_body({"name": "x", "nodes": [], "connections": {}, "id": "1", "active": True,
                              "settings": {"executionOrder": "v1", "bogus": 1, "errorWorkflow": "9"}})
        self.assertEqual(set(body), {"name", "nodes", "connections", "settings"})
        self.assertEqual(body["settings"], {"executionOrder": "v1", "errorWorkflow": "9"})

    def test_same_name_workflow_of_the_owner_is_never_adopted(self):
        api = FakeApi({self.names["llm_router"]: "42"}, foreign=[self.names["llm_router"]])
        ids = deploy.ensure_workflow_ids(api, ["llm_router"])
        self.assertEqual(ids["llm_router"], "new1")

    def test_credential_choice_kept_and_asked(self):
        creds = [{"id": "a", "type": "gmailOAuth2", "name": "Gmail 1"}, {"id": "b", "type": "gmailOAuth2", "name": "Gmail 2"}]
        found = deploy.find_credential_ids(FakeApi(creds=creds), choose=lambda key, matches: matches[1])
        self.assertEqual(found["gmailOAuth2"]["id"], "b")
        # the saved id is kept on the next run without asking
        found = deploy.find_credential_ids(FakeApi(creds=creds), choose=lambda key, matches: self.fail("asked again"))
        self.assertEqual(found["gmailOAuth2"]["id"], "b")

    def test_dependency_order_and_smoke_not_published(self):
        api = FakeApi()
        keys = list(deploy.build.WORKFLOWS)
        ids = {k: f"id_{k}" for k in keys}
        built = {self.names[k]: {"name": self.names[k]} for k in keys}
        with mock.patch.object(deploy, "built_workflows", return_value=built):
            deploy.upload_workflows(api, keys, ids)
        updates = [c[1] for c in api.calls if c[0] == "update"]
        self.assertEqual(updates, [f"id_{k}" for k in deploy.build.WORKFLOWS])
        published = [c[1] for c in api.calls if c[0] == "publish"]
        self.assertNotIn("id_smoke_test", published)
        self.assertNotIn("id_setup", published)
        self.assertIn("id_worker_gateway", published)
        with mock.patch.object(deploy, "built_workflows", return_value=built):
            api.calls.clear()
            deploy.upload_workflows(api, ["smoke_test"], ids, publish_smoke=True)
        self.assertIn(("publish", "id_smoke_test"), api.calls)
        api.calls.clear()
        with mock.patch.object(deploy, "built_workflows", return_value=built):
            deploy.upload_workflows(api, ["setup", "smoke_test"], ids, publish_smoke=True)
        self.assertNotIn(("publish", "id_setup"), api.calls)

    def test_trial_message(self):
        self.assertIn("free trial", deploy.trial_hint(N8nApiError(403, "forbidden")))
        self.assertNotIn("free trial", deploy.trial_hint(N8nApiError(500, "boom")))

    def test_credential_mapping_by_type(self):
        creds = [{"id": "g1", "name": "Google Sheets account", "type": "googleSheetsOAuth2Api"},
                 {"id": "a1", "name": "Anthropic account", "type": "anthropicApi"},
                 {"id": "h1", "name": "Other header", "type": "httpHeaderAuth"},
                 {"id": "h2", "name": "Huntstack worker gateway", "type": "httpHeaderAuth"}]
        found = deploy.find_credential_ids(FakeApi(creds=creds))
        self.assertEqual(found["googleSheetsOAuth2Api"]["id"], "g1")
        self.assertEqual(found["anthropicApi"]["id"], "a1")
        self.assertEqual(found["workerGatewayHeaderAuth"]["id"], "h2")
        self.assertNotIn("openAiApi", found)
        self.assertEqual(json.loads(deploy.LOCAL.read_text())["credentials"]["anthropicApi"]["id"], "a1")


if __name__ == "__main__":
    unittest.main()
