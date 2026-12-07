// WHY: Validates the worker's result before any Sheet is touched: known status, bounded note, and an optional screenshot that must be a PNG.
// UPSTREAM: "Result" webhook (POST body {id, status, note, screenshot_b64?}). DOWNSTREAM: "Result request valid?" IF.
// @include shared/application_status.js
const MAX_SCREENSHOT_B64 = 10 * 1024 * 1024;
const b = $json.body || {};
const bad = error => ({ json: { ok: false, code: 400, error } });
if (typeof b.id !== 'string' || !b.id.trim() || b.id.length > 300) return bad('id must be a non-empty string');
if (!WORKER_RESULT_STATUSES.includes(b.status)) return bad(`status must be one of: ${WORKER_RESULT_STATUSES.join(', ')}`);
if (b.note !== undefined && typeof b.note !== 'string') return bad('note must be a string');
const shot = b.screenshot_b64 === undefined || b.screenshot_b64 === null ? '' : b.screenshot_b64;
if (typeof shot !== 'string' || shot.length > MAX_SCREENSHOT_B64) return bad('screenshot_b64 must be a base64 string of at most 10 MB');
if (shot) {
  const head = Buffer.from(shot.slice(0, 16), 'base64');
  if (!/^[A-Za-z0-9+/=\s]+$/.test(shot) || head[0] !== 0x89 || head.toString('latin1', 1, 4) !== 'PNG') return bad('screenshot_b64 must be a base64 PNG');
}
return { json: { ok: true, id: b.id.trim(), status: b.status, note: String(b.note || '').trim().slice(0, 800), screenshot_b64: shot } };
