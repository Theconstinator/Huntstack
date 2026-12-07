#!/usr/bin/env python3
"""Build every Huntstack n8n workflow as JSON.

WHY: Workflows are defined here as readable Python, with Code node bodies in n8n/src/, so changes can be
     reviewed and diffed. Never hand-edit n8n/workflows/*.json; change the source and rebuild.
UPSTREAM: n8n/workflow_building_blocks.py (node builders), n8n/config.json (ids, schedules_enabled), n8n/src/ (code, prompts).
DOWNSTREAM: n8n/workflows/*.json, uploaded to n8n Cloud.

Usage: python3 n8n/build.py
"""
from workflow_building_blocks import CFG, ROOT, Workflow, has_cred, switch_rule

OUT = ROOT / "workflows"
GOOGLE_API = "https://www.googleapis.com"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
BROWSER = {"User-Agent": "Mozilla/5.0 (Macintosh; personal job search agent)", "Accept-Language": "de-AT,de;q=0.9,en;q=0.8"}


def on_error_alert():
    """Why: every workflow reports crashes through the Error handler workflow once it exists."""
    wid = CFG["workflows"].get("error_handler")
    return {"errorWorkflow": wid} if wid else {}


def schedule_disabled():
    """Why: schedule triggers stay off unless config.json sets schedules_enabled, so re-uploads keep the owner's choice."""
    return None if CFG.get("schedules_enabled") else True


def llm_router():
    """Provider-neutral model calls: build request, call provider, normalize, log, retry once, return."""
    w = Workflow("LLM Router", {"callerPolicy": "workflowsFromSameOwner", **on_error_alert()})
    providers = [("anthropic", "Anthropic", "anthropicApi", {"anthropic-version": "2023-06-01"}),
                 ("openai", "OpenAI", "openAiApi", None), ("openrouter", "OpenRouter", "openRouterApi", None),
                 ("gemini", "Gemini", "googlePalmApi", None)]
    w.start()
    w.code("Build request", "llm_router/build_provider_request.js", per_item=True)
    w.add("Provider", "n8n-nodes-base.switch", 3.2, {
        "rules": {"values": [switch_rule("$json.provider", p[0]) for p in providers] + [switch_rule("$json.provider", "noop")]},
        "options": {"fallbackOutput": "extra", "renameFallbackOutput": "skip"}})
    w.chain("Start", "Build request", "Provider")
    for i, (_, label, kind, headers) in enumerate(providers):
        name = w.http(f"Call {label}", "POST", "={{ $json.req.url }}", cred_kind=kind,
                      body_expr="={{ JSON.stringify($json.req.body) }}", headers=headers,
                      disabled=None if has_cred(kind) else True, retryOnFail=True, maxTries=3, waitBetweenTries=5000)
        w.link("Provider", name, out=i)
        w.link(name, "Normalize", out=0)
        w.link(name, "Normalize", out=1)
    w.code("Normalize", "llm_router/normalize_provider_response.js", per_item=True)
    w.code("Log row", "llm_router/build_log_row.js", per_item=True)
    w.sheet_write("Append to Log", "Log", onError="continueRegularOutput")
    w.code("Restore", "llm_router/restore_call_result.js", per_item=True)
    w.is_true("Retry?", "$json.retry")
    w.code("Return", "llm_router/return_result_to_caller.js", per_item=True)
    w.link("Provider", "Return", out=len(providers))        # noop
    w.link("Provider", "Normalize", out=len(providers) + 1)  # skip / unknown provider
    w.chain("Normalize", "Log row", "Append to Log", "Restore", "Retry?")
    w.link("Retry?", "Build request", out=0)
    w.link("Retry?", "Return", out=1)
    return w


def job_agent():
    """Hourly weekday top-up run: settings, scout, filter, score, select, then one sub-workflow run per selected job, report."""
    w = Workflow("Job Agent v0", on_error_alert())
    w.add("Run manually", "n8n-nodes-base.manualTrigger", 1, {})
    w.add("Weekdays hourly 08-18", "n8n-nodes-base.scheduleTrigger", 1.2,
          {"rule": {"interval": [{"field": "cronExpression", "expression": "0 8-18 * * 1-5"}]}}, disabled=schedule_disabled())
    w.sheet_read("Read Settings", "Settings")
    w.code("Settings object", "shared/settings_rows_to_object.js")
    reads = [w.sheet_read(f"Read {tab}", tab, executeOnce=True, alwaysOutputData=True)
             for tab in ["Models", "Profile", "Sources", "Applications", "Apply manually", "Companies"]]
    w.http("Fetch fact bank", "GET",
           f"={GOOGLE_API}/drive/v3/files/{{{{ $('Settings object').first().json.settings.fact_bank_doc }}}}/export?mimeType=text/plain",
           cred_kind="googleDriveOAuth2Api", response="text", on_error="stopWorkflow", executeOnce=True)
    w.code("Load run context", "job_agent/load_run_context.js")
    w.is_true("Room left today?", "$json.ctx.room > 0")
    w.code("List active sources", "job_agent/list_active_sources.js")
    w.http("Fetch source pages", "GET", "={{ $json.source_url }}", headers=BROWSER, response="text",
           batch_interval_ms=2000, on_error="continueRegularOutput")
    w.code("Parse job listings", "job_agent/parse_job_listings.js")
    w.call_workflow("LLM Router (extract jobs)", "llm_router", per_item=True)
    w.code("Normalize and filter jobs", "job_agent/normalize_and_filter_jobs.js")
    w.is_true("Any new jobs?", "$json.noop !== true")
    w.http("Fetch job pages", "GET", "={{ $json.job.url }}", headers=BROWSER, response="text",
           batch_interval_ms=1000, on_error="continueRegularOutput")
    w.code("Extract job descriptions", "job_agent/extract_job_descriptions.js", per_item=True)
    w.call_workflow("LLM Router (score)", "llm_router", per_item=True)
    w.code("Select jobs to apply", "job_agent/select_jobs_to_apply.js")
    w.is_true("Any selected?", "$json.noop !== true")
    w.add("Loop over jobs", "n8n-nodes-base.splitInBatches", 3, {"batchSize": 1, "options": {}})
    w.call_workflow("Process one job", "process_job", onError="continueRegularOutput")
    w.code("Build run report", "job_agent/build_run_report.js")
    w.http("Send run report", "POST", f"{GMAIL_API}/messages/send", cred_kind="gmailOAuth2",
           body_expr="={{ JSON.stringify({ raw: $json.raw }) }}", on_error="stopWorkflow")

    w.link("Run manually", "Read Settings")
    w.link("Weekdays hourly 08-18", "Read Settings")
    w.chain("Read Settings", "Settings object", *reads, "Fetch fact bank", "Load run context", "Room left today?")
    w.link("Room left today?", "List active sources", out=0)  # false (no room left) ends the run silently, no report
    w.chain("List active sources", "Fetch source pages", "Parse job listings", "LLM Router (extract jobs)", "Normalize and filter jobs",
            "Any new jobs?")
    w.link("Any new jobs?", "Fetch job pages", out=0)  # false (nothing new) ends silently
    w.chain("Fetch job pages", "Extract job descriptions", "LLM Router (score)", "Select jobs to apply", "Any selected?")
    w.link("Any selected?", "Loop over jobs", out=0)  # false (nothing selected) ends silently: the report only covers runs that processed jobs
    w.link("Loop over jobs", "Build run report", out=0)  # done
    w.link("Loop over jobs", "Process one job", out=1)   # next job
    w.link("Process one job", "Loop over jobs")
    w.link("Build run report", "Send run report")
    return w


def process_job():
    """One job: idempotency check, tailor, critic, optional revision and recheck, render CV, apply or list."""
    w = Workflow("Process one job", {"callerPolicy": "workflowsFromSameOwner", **on_error_alert()})
    w.start()
    w.sheet_read("Look up job in Applications", "Applications", filter_id_expr="={{ $json.job.id }}",
                 alwaysOutputData=True)
    w.code("Build tailor call", "process_job/build_tailor_call.js")
    w.call_workflow("LLM Router (tailor)", "llm_router", per_item=True)
    w.code("Build critic call", "process_job/build_critic_call.js", per_item=True)
    w.call_workflow("LLM Router (critic)", "llm_router", per_item=True)
    w.code("Build revision call", "process_job/build_revision_call.js", per_item=True)
    w.call_workflow("LLM Router (revise)", "llm_router", per_item=True)
    w.code("Build recheck call", "process_job/build_recheck_call.js", per_item=True)
    w.call_workflow("LLM Router (recheck)", "llm_router", per_item=True)
    w.code("Decide final version", "process_job/decide_final_version.js", per_item=True)
    w.is_true("Ready to render?", "$json.ready")
    w.http("Copy CV template", "POST", f"={GOOGLE_API}/drive/v3/files/{{{{ $json.template_id }}}}/copy?supportsAllDrives=true",
           cred_kind="googleDriveOAuth2Api",
           body_expr="={{ JSON.stringify({ name: $json.file_name, parents: [$json.ctx.settings.applications_folder] }) }}")
    w.code("Build placeholder replacements", "process_job/build_placeholder_replacements.js", per_item=True)
    w.http("Fill CV placeholders", "POST", "=https://docs.googleapis.com/v1/documents/{{ $json.doc_id }}:batchUpdate",
           cred_kind="googleDocsOAuth2Api", body_expr="={{ JSON.stringify($json.body) }}")
    w.http("Export CV as PDF", "GET",
           f"={GOOGLE_API}/drive/v3/files/{{{{ $('Build placeholder replacements').item.json.doc_id }}}}/export?mimeType=application/pdf",
           cred_kind="googleDriveOAuth2Api", response="file")
    w.code("Name PDF and check company", "process_job/name_pdf_and_check_company.js", per_item=True,
           onError="continueErrorOutput")
    w.is_true("Already applied?", "$json.state.duplicate === true")
    w.is_true("Apply by email?", "!!$json.job.apply_email")
    w.code("Build application email", "process_job/build_application_email.js", per_item=True)
    w.is_true("Dry run?", "$('Decide final version').item.json.ctx.settings.dry_run === true")
    w.http("Create Gmail draft", "POST", f"{GMAIL_API}/drafts", cred_kind="gmailOAuth2",
           body_expr="={{ JSON.stringify($json.draft_body) }}")
    w.http("Send application email", "POST", f"{GMAIL_API}/messages/send", cred_kind="gmailOAuth2",
           body_expr="={{ JSON.stringify({ raw: $json.raw }) }}")
    w.code("Build application row", "process_job/build_application_row.js", per_item=True)
    w.sheet_write("Append to Applications", "Applications", onError="continueRegularOutput")
    w.code("Build company row", "process_job/build_company_row.js", per_item=True)
    w.sheet_write("Update Companies", "Companies", match_column="company", onError="continueRegularOutput")
    w.code("Build manual row", "process_job/build_manual_row.js", per_item=True)
    w.sheet_write("Append to Apply manually", "Apply manually", onError="continueRegularOutput")
    w.code("Build parked rows", "process_job/build_parked_rows.js")
    w.code("Pick parked manual row", "process_job/pick_parked_manual_row.js", per_item=True)
    w.sheet_write("Append parked to Apply manually", "Apply manually", onError="continueRegularOutput")
    w.code("Pick parked application row", "process_job/pick_parked_application_row.js", per_item=True)
    w.sheet_write("Append parked to Applications", "Applications", onError="continueRegularOutput")
    w.code("Return job summary", "process_job/return_job_summary.js")

    w.chain("Start", "Look up job in Applications", "Build tailor call", "LLM Router (tailor)", "Build critic call",
            "LLM Router (critic)", "Build revision call", "LLM Router (revise)", "Build recheck call",
            "LLM Router (recheck)", "Decide final version", "Ready to render?")
    w.link("Ready to render?", "Copy CV template", out=0)
    w.link("Ready to render?", "Already applied?", out=1)
    w.link("Already applied?", "Return job summary", out=0)
    w.link("Already applied?", "Build parked rows", out=1)
    w.chain("Copy CV template", "Build placeholder replacements", "Fill CV placeholders", "Export CV as PDF",
            "Name PDF and check company", "Apply by email?")
    for failing in ["Copy CV template", "Fill CV placeholders", "Export CV as PDF", "Name PDF and check company",
                    "Create Gmail draft", "Send application email"]:
        w.link(failing, "Build parked rows", out=1)
    w.link("Apply by email?", "Build application email", out=0)
    w.link("Apply by email?", "Build manual row", out=1)
    w.link("Build application email", "Dry run?")
    w.link("Dry run?", "Create Gmail draft", out=0)
    w.link("Dry run?", "Send application email", out=1)
    w.link("Create Gmail draft", "Build application row")
    w.link("Send application email", "Build application row")
    w.chain("Build application row", "Append to Applications", "Build company row", "Update Companies", "Return job summary")
    w.chain("Build manual row", "Append to Apply manually", "Return job summary")
    w.chain("Build parked rows", "Pick parked manual row", "Append parked to Apply manually",
            "Pick parked application row", "Append parked to Applications", "Return job summary")
    return w


def inbox_triage():
    """Why: weekday-morning mailbox check: classifies application replies and updates the tracker, or in
    preview mode only writes what it would do to the `Triage preview` tab."""
    w = Workflow("Inbox triage", on_error_alert())
    w.add("Run manually", "n8n-nodes-base.manualTrigger", 1, {})
    w.add("Weekdays 07:00", "n8n-nodes-base.scheduleTrigger", 1.2,
          {"rule": {"interval": [{"field": "cronExpression", "expression": "0 7 * * 1-5"}]}}, disabled=schedule_disabled())
    w.sheet_read("Read Settings", "Settings")
    w.code("Settings object", "shared/settings_rows_to_object.js")
    reads = [w.sheet_read(f"Read {tab}", tab, executeOnce=True, alwaysOutputData=True)
             for tab in ["Models", "Applications", "Companies", "Agency report queue"]]
    w.code("Plan Gmail search", "inbox_triage/plan_gmail_search.js")
    w.http("List Gmail messages", "GET",
           f"={GMAIL_API}/messages?maxResults=500&q={{{{ encodeURIComponent($json.q) }}}}", cred_kind="gmailOAuth2",
           on_error="stopWorkflow", pagination={
               "paginationMode": "updateAParameterInEachRequest",
               "parameters": {"parameters": [{"type": "qs", "name": "pageToken", "value": "={{ $response.body.nextPageToken }}"}]},
               "paginationCompleteWhen": "other", "completeExpression": "={{ !$response.body.nextPageToken }}",
               "limitPagesFetched": True, "maxRequests": 2})
    w.code("Build message fetch list", "inbox_triage/build_message_fetch_list.js")
    w.is_true("Any messages?", "$json.noop !== true")
    w.http("Fetch Gmail messages", "GET", f"={GMAIL_API}/messages/{{{{ $json.id }}}}?format=full&fields=id,internalDate,snippet,payload",
           cred_kind="gmailOAuth2", batch_interval_ms=150, on_error="continueRegularOutput")
    w.code("Prefilter application emails", "inbox_triage/prefilter_application_emails.js")
    w.code("Build classification calls", "inbox_triage/build_classification_calls.js", per_item=True)
    w.call_workflow("LLM Router (classify)", "llm_router", per_item=True)
    w.code("Plan triage actions", "inbox_triage/plan_triage_actions.js")
    targets = ["applications", "companies", "agency_report", "unmatched", "email", "preview", "checkpoint"]
    w.route("Route triage actions", "_target", targets)
    writers = [
        w.sheet_write("Update Applications status", "Applications", match_column="id", ignore_extra=True, onError="continueRegularOutput"),
        w.sheet_write("Update Companies rejections", "Companies", match_column="company", ignore_extra=True, onError="continueRegularOutput"),
        w.sheet_write("Append to Agency report queue", "Agency report queue", onError="continueRegularOutput"),
        w.sheet_write("Append to Unmatched emails", "Unmatched emails", onError="continueRegularOutput"),
        w.http("Send interview notice", "POST", f"{GMAIL_API}/messages/send", cred_kind="gmailOAuth2",
               body_expr="={{ JSON.stringify({ raw: $json.raw }) }}", on_error="continueRegularOutput"),
        w.sheet_write("Append to Triage preview", "Triage preview", onError="continueRegularOutput"),
        w.sheet_write("Save last_gmail_check", "Settings", match_column="key", ignore_extra=True, onError="continueRegularOutput"),
    ]

    w.link("Run manually", "Read Settings")
    w.link("Weekdays 07:00", "Read Settings")
    w.chain("Read Settings", "Settings object", *reads, "Plan Gmail search", "List Gmail messages",
            "Build message fetch list", "Any messages?")
    w.link("Any messages?", "Fetch Gmail messages", out=0)
    w.chain("Fetch Gmail messages", "Prefilter application emails", "Build classification calls",
            "LLM Router (classify)", "Plan triage actions", "Route triage actions")
    for i, writer in enumerate(writers):  # checkpoint is the last output, so it runs after the other writes
        w.link("Route triage actions", writer, out=i)
    return w


def evening_summary():
    """Why: end-of-day email with the day's applications, rejections, interviews, cost and parked reasons;
    first moves good parked jobs that are missing onto the `Apply manually` tab."""
    w = Workflow("Evening summary", on_error_alert())
    w.add("Run manually", "n8n-nodes-base.manualTrigger", 1, {})
    w.add("Weekdays 18:30", "n8n-nodes-base.scheduleTrigger", 1.2,
          {"rule": {"interval": [{"field": "cronExpression", "expression": "30 18 * * 1-5"}]}}, disabled=schedule_disabled())
    w.sheet_read("Read Settings", "Settings")
    w.code("Settings object", "shared/settings_rows_to_object.js")
    reads = [w.sheet_read(f"Read {tab}", tab, executeOnce=True, alwaysOutputData=True)
             for tab in ["Applications", "Apply manually", "Log", "Agency report queue"]]
    w.http("Fetch sheet tab ids", "GET",
           f"=https://sheets.googleapis.com/v4/spreadsheets/{CFG['sheet_id']}?fields=sheets.properties(sheetId,title)",
           cred_kind="googleSheetsOAuth2Api", on_error="continueRegularOutput", executeOnce=True)
    w.code("Plan evening summary", "evening_summary/plan_evening_summary.js")
    w.route("Route summary actions", "_target", ["manual", "email"])
    w.sheet_write("Append to Apply manually", "Apply manually", onError="continueRegularOutput")
    w.http("Send evening summary", "POST", f"{GMAIL_API}/messages/send", cred_kind="gmailOAuth2",
           body_expr="={{ JSON.stringify({ raw: $json.raw }) }}", on_error="stopWorkflow")

    w.link("Run manually", "Read Settings")
    w.link("Weekdays 18:30", "Read Settings")
    w.chain("Read Settings", "Settings object", *reads, "Fetch sheet tab ids", "Plan evening summary", "Route summary actions")
    w.link("Route summary actions", "Append to Apply manually", out=0)
    w.link("Route summary actions", "Send evening summary", out=1)
    return w


def error_handler():
    """Emails the workflow name, node and error whenever another Huntstack workflow crashes."""
    w = Workflow("Error handler")
    w.add("Error Trigger", "n8n-nodes-base.errorTrigger", 1, {})
    w.sheet_read("Read Settings", "Settings")
    w.code("Build error alert email", "error_handler/build_error_alert_email.js")
    w.http("Send error alert", "POST", f"{GMAIL_API}/messages/send", cred_kind="gmailOAuth2",
           body_expr="={{ JSON.stringify({ raw: $json.raw }) }}", on_error="stopWorkflow")
    w.chain("Error Trigger", "Read Settings", "Build error alert email", "Send error alert")
    return w


def smoke_test():
    """Setup check: Sheets access plus one call per model role through the LLM Router."""
    w = Workflow("Smoke test")
    w.add("Run test", "n8n-nodes-base.manualTrigger", 1, {})
    w.sheet_read("Read Settings", "Settings")
    w.code("Settings object", "shared/settings_rows_to_object.js")
    w.sheet_read("Read Models", "Models", executeOnce=True)
    w.code("Build calls", "smoke_test/build_test_calls.js")
    w.call_workflow("LLM Router", "llm_router", per_item=True)
    w.chain("Run test", "Read Settings", "Settings object", "Read Models", "Build calls", "LLM Router")
    return w


if __name__ == "__main__":
    import json
    OUT.mkdir(exist_ok=True)
    for fname, build in [("llm-router.json", llm_router), ("job-agent-v0.json", job_agent),
                         ("process-one-job.json", process_job), ("inbox-triage.json", inbox_triage),
                         ("evening-summary.json", evening_summary), ("error-handler.json", error_handler),
                         ("smoke-test.json", smoke_test)]:
        (OUT / fname).write_text(json.dumps(build().json(), indent=2, ensure_ascii=False) + "\n")
        print("wrote", OUT / fname)
