// WHY: Several workflows read the Models tab (role, provider, model, prices); this turns its rows into {role: row}.
// UPSTREAM: none (pure function) fed with the items of a "Read Models" Google Sheets node.
// DOWNSTREAM: inbox_triage/build_classification_calls.js, job_agent/load_run_context.js, smoke_test/build_test_calls.js.

// Why: turns Sheet rows into {role: row}, so callers pick a model by role name.
function modelsFromRows(items) {
  const models = {};
  for (const it of items) models[String(it.json.role).trim()] = it.json;
  return models;
}
