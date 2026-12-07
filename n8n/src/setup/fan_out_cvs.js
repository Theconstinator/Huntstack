// WHY: One item per CV (carrying the request's ids and notes), so the next HTTP node exports each CV Doc as text.
// UPSTREAM: "Check build_fact_bank request" or "Check build_templates request" (whichever ran: sheet_id, folder_id, request_id, cvs, extra_facts, target_roles).
// DOWNSTREAM: "Export CV text (...)".
// @include shared/optional_node.js
const { cvs, ...shared } = { ...firstJson('Check build_templates request'), ...firstJson('Check build_fact_bank request') };
return cvs.map(cv => ({ json: { ...shared, ...cv } }));
