// WHY: Accepts either an uploaded CV file (base64) or an existing Google Doc id for one CV variant, and prepares the
//      Drive call; rejects anything else before a file is created.
// UPSTREAM: "ingest_cv webhook" (POST body {variant, file_name, mime, data_base64} or {variant, google_doc_id}; optional folder_id).
// DOWNSTREAM: "ingest_cv request valid?" IF, then "Upload or copy?".
// @include setup/request_checks.js
const b = $json.body || {};
const idProblem = requestIdProblem(b.request_id);
if (idProblem) return rejectRequest(idProblem);
if (!VARIANT_PATTERN.test(String(b.variant))) return rejectRequest('variant must be 1-30 characters: lowercase letters, digits, _, starting with a letter');
if (b.folder_id !== undefined && !ID_PATTERN.test(String(b.folder_id))) return rejectRequest('folder_id is not a Drive id');
const base = { ok: true, request_id: b.request_id, variant: b.variant, folder_id: b.folder_id || '', doc_name: `Huntstack CV ${b.variant}` };
if (b.google_doc_id !== undefined) {
  if (!ID_PATTERN.test(String(b.google_doc_id))) return rejectRequest('google_doc_id is not a Drive id');
  return { json: { ...base, mode: 'copy', google_doc_id: b.google_doc_id } };
}
const data = String(b.data_base64 || '').replace(/^data:[^,]*,/, '').replace(/\s+/g, '');
if (!data || !/^[A-Za-z0-9+/]+={0,2}$/.test(data)) return rejectRequest('data_base64 must be the base64 of the file');
if (!/^[\w.+-]+\/[\w.+-]+$/.test(String(b.mime))) return rejectRequest('mime must be a media type such as application/pdf');
return { json: { ...base, mode: 'upload', mime: b.mime, data_base64: data } };
