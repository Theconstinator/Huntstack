// WHY: Builds the one `writer` model call that proposes the shared placeholder set from every CV text (capped in size; cut CVs are reported).
// UPSTREAM: "Fan out CVs (templates)" (variants, target_roles), "Export CV text (templates)" (texts, same order), "Read Models (templates)" (Models tab values).
// DOWNSTREAM: "LLM Router (templates)"; `truncated` travels with the call and comes back from the router.
// @include setup/sheet_values.js
// @include setup/template_rules.js
const cvs = $('Fan out CVs (templates)').all().map(i => i.json);
const capped = capCvTexts($('Export CV text (templates)').all().map((item, i) => ({ variant: cvs[i].variant, text: String(item.json.data || '') })));
const models = modelsByRole($json.values);
if (!models.writer) throw new Error('Models tab has no usable row for role "writer"');
return { json: { ...templateProposalCall(models.writer, capped.texts, cvs[0].target_roles), truncated: capped.truncated } };
