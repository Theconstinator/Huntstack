// WHY: Shared validation helpers for the setup webhooks, so every action rejects bad input the same way before any Google call.
// UPSTREAM: none (pure functions). DOWNSTREAM: setup/check_*_request.js Code nodes, n8n/tests/setup_request_checks.test.js.

const ID_PATTERN = /^[A-Za-z0-9_-]{10,}$/;
const VARIANT_PATTERN = /^[a-z][a-z0-9_]{0,29}$/;
const REQUEST_ID_PATTERN = /^[A-Za-z0-9_-]{16,64}$/;

// Why: the answer every check node gives for a rejected request (the webhook responds with `code` and `error`).
const rejectRequest = error => ({ json: { ok: false, code: 400, error } });

// Why: create actions are retried safely: files carry the request id, so a repeated request finds them instead of creating copies.
const requestIdProblem = id => (REQUEST_ID_PATTERN.test(String(id)) ? '' : 'request_id must be 16-64 characters: letters, digits, _ -');

// Why: the problem with a list of {variant, doc_id} CVs as a sentence, or '' when it is usable; variants become Settings keys, so they must be unique lowercase names.
function cvListProblem(cvs) {
  if (!Array.isArray(cvs) || !cvs.length) return 'cvs must be a non-empty list of {variant, doc_id}';
  const seen = new Set();
  for (const cv of cvs) {
    if (!cv || !VARIANT_PATTERN.test(String(cv.variant))) return 'each cv needs a variant of 1-30 characters: lowercase letters, digits, _, starting with a letter';
    if (!ID_PATTERN.test(String(cv.doc_id))) return `cv "${cv.variant}" needs a doc_id`;
    if (cv.variant === 'owner') return 'variant "owner" is reserved for facts the owner typed in';
    if (seen.has(cv.variant)) return `variant "${cv.variant}" is listed twice`;
    seen.add(cv.variant);
  }
  return '';
}
