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
    w.is_true("Send run report?", "$('Settings object').first().json.settings.run_report_email === true")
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
    w.link("Build run report", "Send run report?")
    w.link("Send run report?", "Send run report", out=0)  # true sends; false (run_report_email off, the default) ends silently; the evening summary covers the day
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
    w.is_true("Portal channel?", "$json.job.automatable === true")
    w.code("Build queued portal row", "process_job/build_queued_portal_row.js", per_item=True)
    w.sheet_write("Append queued to Applications", "Applications", onError="continueRegularOutput")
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
    w.link("Apply by email?", "Portal channel?", out=1)
    w.link("Portal channel?", "Build queued portal row", out=0)
    w.link("Portal channel?", "Build manual row", out=1)
    w.chain("Build queued portal row", "Append queued to Applications", "Build company row")  # then the email path's company update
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


def worker_gateway():
    """Phase 3a: authenticated webhooks the local browser worker calls (claim a queued job, report a result,
    ask the LLM Router). Every path ends in exactly one Respond to Webhook node. Each endpoint has its
    own error and rejection responders, so no branch has to rejoin; a failing Sheet, Drive, Gmail or router call answers 500."""
    w = Workflow("Worker gateway", on_error_alert())
    ok_body = "={{ JSON.stringify($json.response) }}"
    err_body = ("={{ JSON.stringify({ ok: false, error: String(($json.error && ($json.error.message || $json.error.description || $json.error)) "
                "|| 'internal error').slice(0, 300) }) }}")
    rejected_body = "={{ JSON.stringify({ ok: false, error: $json.error }) }}"

    def endpoint(key, path):
        """Why: webhook, request check, valid? IF, plus the rejection and error responders every endpoint needs."""
        w.webhook(f"{key} webhook", f"huntstack-worker/{path}")
        w.code(f"Check {path} request", f"worker_gateway/check_{path}_request.js")
        w.is_true(f"{key} request valid?", "$json.ok === true")
        w.respond(f"Respond rejected ({path})", rejected_body, "={{ $json.code }}")
        w.respond(f"Respond error ({path})", err_body, 500)
        w.chain(f"{key} webhook", f"Check {path} request", f"{key} request valid?")
        w.link(f"{key} request valid?", f"Respond rejected ({path})", out=1)

    def fail_to(node, path):
        """Why: sends a node's error output to the endpoint's 500 responder."""
        w.link(node, f"Respond error ({path})", out=1)

    # ---- claim ------------------------------------------------------------------------------------
    endpoint("Claim", "claim")
    w.sheet_read("Read Settings (claim)", "Settings", onError="continueErrorOutput")
    w.code("Claim settings", "worker_gateway/claim_settings.js")
    w.is_true("Claim paused?", "$json.settings.paused === true")
    w.respond("Respond no job", "={{ JSON.stringify({ job: null, reason: $json.reason || '' }) }}")
    w.sheet_read("Read Profile (claim)", "Profile", executeOnce=True, alwaysOutputData=True, onError="continueErrorOutput")
    w.sheet_read("Read Applications (claim)", "Applications", executeOnce=True, alwaysOutputData=True, onError="continueErrorOutput")
    w.code("Pick claimable row", "worker_gateway/pick_claimable_row.js")
    w.route("Route pick", "_target", ["flag", "manual", "claim"])
    w.sheet_write("Flag unworkable row", "Applications", match_column="id", ignore_extra=True, onError="continueRegularOutput")
    w.sheet_write("Append flagged to Apply manually", "Apply manually", onError="continueRegularOutput")
    w.is_true("Claim found a job?", "$json.noop !== true")
    w.sheet_write("Lock row", "Applications", match_column="id", ignore_extra=True, onError="continueErrorOutput")
    doc_id = "{{ $('Pick claimable row').first().json.claim.row.cv_doc_id }}"
    w.http("Get CV doc name", "GET", f"={GOOGLE_API}/drive/v3/files/{doc_id}?fields=name&supportsAllDrives=true",
           cred_kind="googleDriveOAuth2Api")
    w.http("Export claimed CV as PDF", "GET", f"={GOOGLE_API}/drive/v3/files/{doc_id}/export?mimeType=application/pdf",
           cred_kind="googleDriveOAuth2Api", response="file")
    w.code("Build claim response", "worker_gateway/build_claim_response.js", onError="continueErrorOutput")
    w.respond("Respond claim", ok_body)
    w.code("Mark claim failed", "worker_gateway/mark_claim_failed.js")
    w.sheet_write("Update failed claim row", "Applications", match_column="id", ignore_extra=True, onError="continueErrorOutput")
    w.chain("Claim request valid?", "Read Settings (claim)", "Claim settings", "Claim paused?")
    w.link("Claim paused?", "Respond no job", out=0)
    w.link("Claim paused?", "Read Profile (claim)", out=1)
    w.chain("Read Profile (claim)", "Read Applications (claim)", "Pick claimable row", "Route pick")
    w.link("Route pick", "Flag unworkable row", out=0)  # these two branches end; the claim answer does not wait for them
    w.link("Route pick", "Append flagged to Apply manually", out=1)
    w.link("Route pick", "Claim found a job?", out=2)
    w.link("Claim found a job?", "Respond no job", out=1)
    w.link("Claim found a job?", "Lock row", out=0)
    w.chain("Lock row", "Get CV doc name", "Export claimed CV as PDF", "Build claim response", "Respond claim")
    for failing in ["Read Settings (claim)", "Read Profile (claim)", "Read Applications (claim)", "Lock row", "Update failed claim row"]:
        fail_to(failing, "claim")
    for failing in ["Get CV doc name", "Export claimed CV as PDF", "Build claim response"]:
        w.link(failing, "Mark claim failed", out=1)
    w.chain("Mark claim failed", "Update failed claim row")
    w.link("Update failed claim row", "Respond error (claim)", out=0)

    # ---- result -----------------------------------------------------------------------------------
    endpoint("Result", "result")
    w.sheet_read("Read Applications (result)", "Applications", filter_id_expr="={{ $json.id }}", alwaysOutputData=True,
                 onError="continueErrorOutput")
    w.sheet_read("Read Settings (result)", "Settings", executeOnce=True, onError="continueErrorOutput")
    w.code("Plan result", "worker_gateway/plan_result.js")
    w.is_true("Result plan ok?", "$json.ok === true")
    w.is_true("Has screenshot?", "$json.has_screenshot === true")
    w.http("Get CV doc name (result)", "GET",
           f"={GOOGLE_API}/drive/v3/files/{{{{ $('Plan result').first().json.row.cv_doc_id }}}}?fields=name&supportsAllDrives=true",
           cred_kind="googleDriveOAuth2Api", on_error="continueRegularOutput")
    w.code("Build screenshot file", "worker_gateway/build_screenshot_file.js")
    w.drive_upload("Upload screenshot", "={{ $json.file_name }}", "={{ $('Plan result').first().json.folder_id }}",
                   onError="continueRegularOutput")
    w.code("Build result row", "worker_gateway/build_result_row.js")
    w.sheet_write("Update result row", "Applications", match_column="id", ignore_extra=True, onError="continueErrorOutput")
    w.code("Build result manual row", "worker_gateway/build_result_manual_row.js")
    w.is_true("Needs manual row?", "$json.noop !== true")
    w.sheet_write("Append result to Apply manually", "Apply manually", onError="continueRegularOutput")
    w.respond("Respond result ok", "={{ JSON.stringify({ ok: true }) }}")
    w.link("Result request valid?", "Read Applications (result)", out=0)
    w.chain("Read Applications (result)", "Read Settings (result)", "Plan result", "Result plan ok?")
    w.link("Result plan ok?", "Has screenshot?", out=0)
    w.link("Result plan ok?", "Respond rejected (result)", out=1)
    w.link("Has screenshot?", "Get CV doc name (result)", out=0)
    w.link("Has screenshot?", "Build result row", out=1)
    w.chain("Get CV doc name (result)", "Build screenshot file", "Upload screenshot", "Build result row", "Update result row",
            "Build result manual row", "Needs manual row?")
    w.link("Needs manual row?", "Append result to Apply manually", out=0)
    w.link("Needs manual row?", "Respond result ok", out=1)
    w.link("Append result to Apply manually", "Respond result ok", out=0)
    for failing in ["Read Applications (result)", "Read Settings (result)", "Update result row"]:
        fail_to(failing, "result")

    # ---- llm --------------------------------------------------------------------------------------
    endpoint("LLM", "llm")
    w.sheet_read("Read Models (llm)", "Models", executeOnce=True, onError="continueErrorOutput")
    w.sheet_read("Read Settings (llm)", "Settings", executeOnce=True, onError="continueErrorOutput")
    w.sheet_read("Read Log (llm)", "Log", executeOnce=True, alwaysOutputData=True, onError="continueErrorOutput")
    w.code("Build gateway LLM call", "worker_gateway/build_gateway_llm_call.js")
    w.is_true("LLM request ready?", "$json.ok === true")
    w.call_workflow("LLM Router (gateway)", "llm_router", per_item=True, onError="continueErrorOutput")
    w.code("Build llm response", "worker_gateway/build_llm_response.js")
    w.respond("Respond llm", ok_body)
    w.link("LLM request valid?", "Read Models (llm)", out=0)
    w.chain("Read Models (llm)", "Read Settings (llm)", "Read Log (llm)", "Build gateway LLM call", "LLM request ready?")
    w.link("LLM request ready?", "LLM Router (gateway)", out=0)
    w.link("LLM request ready?", "Respond rejected (llm)", out=1)
    w.chain("LLM Router (gateway)", "Build llm response", "Respond llm")
    for failing in ["Read Models (llm)", "Read Settings (llm)", "Read Log (llm)", "LLM Router (gateway)"]:
        fail_to(failing, "llm")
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
                         ("evening-summary.json", evening_summary), ("worker-gateway.json", worker_gateway),
                         ("error-handler.json", error_handler),
                         ("smoke-test.json", smoke_test)]:
        (OUT / fname).write_text(json.dumps(build().json(), indent=2, ensure_ascii=False) + "\n")
        print("wrote", OUT / fname)
