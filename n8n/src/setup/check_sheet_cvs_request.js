// WHY: Validates the body shared by build_fact_bank and build_templates: the Sheet, the Huntstack folder and the converted CV Docs.
// UPSTREAM: "build_fact_bank webhook" / "build_templates webhook" (POST body {sheet_id, folder_id, cvs:[{variant, doc_id}],
//           extra_facts or target_roles}). DOWNSTREAM: the "... request valid?" IF, then "Read Models".
// @include setup/request_checks.js
const b = $json.body || {};
const idProblem = requestIdProblem(b.request_id);
if (idProblem) return rejectRequest(idProblem);
if (!ID_PATTERN.test(String(b.sheet_id))) return rejectRequest('sheet_id is not a Sheet id');
if (!ID_PATTERN.test(String(b.folder_id))) return rejectRequest('folder_id is not a Drive id');
const problem = cvListProblem(b.cvs);
if (problem) return rejectRequest(problem);
return {
  json: {
    ok: true, request_id: b.request_id, sheet_id: b.sheet_id, folder_id: b.folder_id,
    cvs: b.cvs.map(cv => ({ variant: cv.variant, doc_id: cv.doc_id })),
    extra_facts: String(b.extra_facts || '').slice(0, 20000), target_roles: String(b.target_roles || '').slice(0, 1000),
  },
};
