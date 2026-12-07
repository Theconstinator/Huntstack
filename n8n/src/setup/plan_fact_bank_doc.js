// WHY: Checks the model's facts against the CV texts and prepares the fact bank Doc text; refuses (502) instead of writing an unreadable
//      or fully unverified fact bank. Facts whose numbers or names are not in their source go under "UNVERIFIED, review".
// UPSTREAM: "LLM Router (fact bank)" (item with `llm`), "Fan out CVs (fact bank)" (variants, extra_facts), "Export CV text (fact bank)" (full texts).
// DOWNSTREAM: "Fact bank ready?" IF, then "Create fact bank Doc".
// @include setup/fact_bank_rules.js
const llm = $json.llm || {};
if (!llm.ok) return { json: { ok: false, code: 502, error: `model call failed: ${String(llm.error || 'no answer').slice(0, 200)}` } };
const cvs = $('Fan out CVs (fact bank)').all().map(i => i.json);
const sourceTexts = { owner: cvs[0].extra_facts };
$('Export CV text (fact bank)').all().forEach((item, i) => { sourceTexts[cvs[i].variant] = String(item.json.data || ''); });
const review = reviewFacts(llm.data.facts, sourceTexts);
if (!review.verified.length) return { json: { ok: false, code: 502, error: 'no fact could be verified against the CV texts' } };
return { json: { ok: true, text: formatFactBank(review), facts: review.verified.length, unverified: review.unverified.length, truncated: $json.truncated || [] } };
