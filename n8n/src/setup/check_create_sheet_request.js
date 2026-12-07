// WHY: Rejects a create_sheet request without a request_id, with too many rows, with unknown Settings or Profile keys or without usable `fast` and `writer` model rows,
//      before any Google file is created.
// UPSTREAM: "create_sheet webhook" (POST body {settings, profile, sources, models}). DOWNSTREAM: "create_sheet request valid?" IF.
// @include shared/model_rows.js
// @include setup/request_checks.js
// @include setup/sheet_layout.js
const b = $json.body || {};
const idProblem = requestIdProblem(b.request_id);
if (idProblem) return rejectRequest(idProblem);
const MAX_SOURCES = 200;
const MAX_MODELS = 20;
const isObject = v => v === undefined || (v !== null && typeof v === 'object' && !Array.isArray(v));
if (!isObject(b.settings) || !isObject(b.profile)) return rejectRequest('settings and profile must be objects of key: value');
for (const [tab, given] of [['Settings', b.settings], ['Profile', b.profile]]) {
  const unknown = unknownKeys(SHEET_SCHEMA, tab, given);
  if (unknown.length) return rejectRequest(`unknown ${tab} keys: ${unknown.join(', ')}`);
}
if (b.sources !== undefined && (!Array.isArray(b.sources) || b.sources.length > MAX_SOURCES)) return rejectRequest(`sources must be a list of at most ${MAX_SOURCES}`);
if (Array.isArray(b.models) && b.models.length > MAX_MODELS) return rejectRequest(`models may have at most ${MAX_MODELS} rows`);
const models = Array.isArray(b.models) ? b.models.filter(m => m && typeof m === 'object') : [];
const byRole = modelsFromRows(models.map(m => ({ json: m })));
for (const role of ['fast', 'writer']) {
  if (!byRole[role] || !byRole[role].provider || !byRole[role].model) return rejectRequest(`models needs a row for role "${role}" with provider and model`);
}
return { json: { ok: true, request_id: b.request_id, req: { settings: b.settings || {}, profile: b.profile || {}, sources: b.sources || [], models } } };
