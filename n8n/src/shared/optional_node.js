// WHY: Nodes on a branch that did not run cannot be read in n8n (it throws); these helpers treat them as empty.
// UPSTREAM: none (pure functions over the $ node accessor). DOWNSTREAM: job_agent/build_run_report.js,
//           job_agent/load_run_context.js, process_job/return_job_summary.js, inbox_triage/plan_triage_actions.js,
//           evening_summary/plan_evening_summary.js, setup/fan_out_cvs.js, setup/plan_fact_bank_settings.js.

// Why: true only if the named node ran in this execution.
function nodeRan(name) {
  try { return $(name).isExecuted; } catch (e) { return false; }
}

// Why: first item's json of a node, or {} when the node did not run.
function firstJson(name) {
  try { return $(name).first().json; } catch (e) { return {}; }
}

// Why: all item jsons of a node, or [] when it did not run; empty rows (blank Sheet tab) are dropped.
function allJson(name) {
  try { return $(name).all().map(i => i.json).filter(r => Object.keys(r).length); } catch (e) { return []; }
}
