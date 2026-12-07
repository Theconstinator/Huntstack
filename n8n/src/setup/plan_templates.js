// WHY: Checks and cleans the model's proposal, then makes one item per CV carrying the shared placeholders, that CV's texts and its own
//      request id (request_id + "_" + variant, so each template can be found again on a retry); a bad proposal becomes one refusal (502) item.
// UPSTREAM: "LLM Router (templates)" (item with `llm`), "Fan out CVs (templates)" (variants, doc ids, folder), "Export CV text (templates)" (full texts).
// DOWNSTREAM: "Template proposal ok?" IF, then "Find template by request".
// @include setup/template_rules.js
const llm = $json.llm || {};
if (!llm.ok) return { json: { ok: false, code: 502, error: `model call failed: ${String(llm.error || 'no answer').slice(0, 200)}` } };
const cvs = $('Fan out CVs (templates)').all().map(i => i.json);
const texts = $('Export CV text (templates)').all().map(i => String(i.json.data || ''));
const proposal = cleanProposal(llm.data, cvs.map(cv => cv.variant), texts);
if (proposal.error) return { json: { ok: false, code: 502, error: proposal.error } };
return cvs.map(cv => ({
  json: {
    ok: true, variant: cv.variant, doc_id: cv.doc_id, sheet_id: cv.sheet_id, folder_id: cv.folder_id, request_id: `${cv.request_id}_${cv.variant}`,
    placeholders: proposal.placeholders, spans: proposal.spans[cv.variant], profile: proposal.profile, truncated: $json.truncated || [],
  },
}));
