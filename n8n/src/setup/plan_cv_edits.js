// WHY: For one CV, decides between editing a copy of the CV (placeholders replace the proposed texts) and the built-in template,
//      and prepares the Drive call that creates the template Doc (tagged with the request id, not yet done) plus the Docs requests that fill it.
// UPSTREAM: "Read original CV structure" (the CV Doc JSON), "Plan templates" (same item: placeholders, spans, folder, request id).
// DOWNSTREAM: "Create template Doc", "Edit template Doc".
// @include setup/template_rules.js
const p = $('Plan templates').item.json;
const plan = planCvEdits($json, p.spans, p.placeholders);
const copy = usesOriginal(plan);
const tags = { huntstack_req: p.request_id, huntstack_done: '0' };
const name = `Huntstack template ${p.variant}`;
return {
  json: {
    variant: p.variant, fallback: !copy, plan,
    create_url: copy ? `https://www.googleapis.com/drive/v3/files/${p.doc_id}/copy` : 'https://www.googleapis.com/drive/v3/files',
    create_body: copy
      ? { name, parents: [p.folder_id], appProperties: tags }
      : { name, mimeType: 'application/vnd.google-apps.document', parents: [p.folder_id], appProperties: tags },
    docs_requests: copy ? plan.requests : fallbackTemplateRequests(p.placeholders),
  },
};
