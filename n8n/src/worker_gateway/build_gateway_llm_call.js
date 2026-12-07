// WHY: Builds the LLM Router request for the worker: the model comes from the Models tab by role, so the worker never knows the provider.
//      Refuses with 429 once today's Log has `worker_llm_daily_cap` rows (Settings, default 50) for workflow "Worker gateway", which bounds
//      spend if the worker loops. Logged under workflow "Worker gateway". No per-job cost cap applies (the gateway cannot tell which job a call belongs to).
// UPSTREAM: "Check llm request", "Read Models (llm)", "Read Settings (llm)", "Read Log (llm)" (this node's input).
// DOWNSTREAM: "LLM request ready?" IF (false answers with `code` and `error`), then "LLM Router (gateway)".
// @include shared/model_rows.js
// @include shared/settings_rows.js
const DEFAULT_CAP = 50;
const req = $('Check llm request').first().json;
const cfg = modelsFromRows($('Read Models (llm)').all())[req.role];
if (!cfg || !cfg.provider || !cfg.model) return { json: { ok: false, code: 400, error: `Models tab has no usable row for role "${req.role}"` } };
const rawCap = settingsFromRows($('Read Settings (llm)').all()).worker_llm_daily_cap;
const cap = String(rawCap === undefined ? '' : rawCap).trim() !== '' && Number.isFinite(Number(rawCap)) ? Number(rawCap) : DEFAULT_CAP;
const today = $now.toISODate();
const callsToday = $input.all().filter(i => i.json.workflow === 'Worker gateway' && String(i.json.time || '').startsWith(today)).length;
if (callsToday >= cap) return { json: { ok: false, code: 429, error: `worker_llm_daily_cap reached: ${callsToday} of ${cap} calls today` } };
return { json: { ok: true, model_cfg: cfg, system: req.system, user: req.user, schema: req.schema, max_tokens: req.max_tokens,
  workflow: 'Worker gateway', job_id: '', step: `worker:${req.role}`, cost_so_far: 0, cost_cap: 0 } };
