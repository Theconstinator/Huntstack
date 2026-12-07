// WHY: Combines every smoke check into one pass/fail list: Sheet tabs and headers, fact bank has F01, each template holds every
//      placeholder key as {{KEY}}, and both model roles answered.
// UPSTREAM: "Plan smoke doc checks" (Sheet checks, Docs to read), "Read doc text" (their text, same order), "LLM Router (smoke)" (this node's input).
// DOWNSTREAM: "Respond smoke" (reads `response`).
const docs = $('Plan smoke doc checks').all().map(i => i.json);
const texts = $('Read doc text').all().map(i => String(i.json.data || ''));
const checks = [...docs[0].tab_checks];
docs.forEach((d, i) => {
  if (d.check === 'fact bank') {
    checks.push({ name: 'fact bank Doc contains F01', ok: /\bF01\b/.test(texts[i]), detail: texts[i] ? '' : 'Doc could not be read' });
    return;
  }
  const missing = d.keys.filter(k => !texts[i].includes(`{{${k}}}`));
  checks.push({ name: `${d.check} Doc contains every placeholder`, ok: !!texts[i] && d.keys.length > 0 && !missing.length,
    detail: texts[i] ? (missing.length ? `missing: ${missing.join(', ')}` : '') : 'Doc could not be read' });
});
for (const item of $input.all()) {
  const llm = item.json.llm || {};
  checks.push({ name: `model role ${item.json.role} answers`, ok: !!llm.ok, detail: llm.ok ? '' : String(llm.error || 'no answer').slice(0, 200) });
}
return { json: { response: { ok: checks.every(c => c.ok), checks } } };
