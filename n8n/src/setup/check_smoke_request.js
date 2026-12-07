// WHY: Rejects a smoke request without a Sheet id before any Google call.
// UPSTREAM: "smoke webhook" (POST body {sheet_id}). DOWNSTREAM: "smoke request valid?" IF.
// @include setup/request_checks.js
const b = $json.body || {};
if (!ID_PATTERN.test(String(b.sheet_id))) return rejectRequest('sheet_id is not a Sheet id');
return { json: { ok: true, sheet_id: b.sheet_id } };
