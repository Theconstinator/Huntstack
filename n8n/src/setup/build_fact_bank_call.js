// WHY: Builds the one `writer` model call that extracts the fact bank from every CV text (capped in size; cut CVs are reported).
// UPSTREAM: "Fan out CVs (fact bank)" (variants), "Export CV text (fact bank)" (texts, same order), "Read Models (fact bank)" (Models tab values).
// DOWNSTREAM: "LLM Router (fact bank)"; `truncated` travels with the call and comes back from the router.
// @include setup/sheet_values.js
// @include setup/fact_bank_rules.js
const cvs = $('Fan out CVs (fact bank)').all().map(i => i.json);
const capped = capCvTexts($('Export CV text (fact bank)').all().map((item, i) => ({ variant: cvs[i].variant, text: String(item.json.data || '') })));
const models = modelsByRole($json.values);
if (!models.writer) throw new Error('Models tab has no usable row for role "writer"');
return { json: { ...factBankCall(models.writer, capped.texts, cvs[0].extra_facts), truncated: capped.truncated } };
