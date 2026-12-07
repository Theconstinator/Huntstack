// WHY: Runs the Sheet-only checks (every schema tab exists with its exact headers; Profile lists CVs and placeholders) and makes one
//      item per Doc to read: the fact bank and each CV template, so the next node can look inside them.
// UPSTREAM: "Read smoke tabs" (batchGet answer, or an `error` item), "Plan smoke reads" (which tabs were asked for).
// DOWNSTREAM: "Read doc text", "Build smoke model calls", "Build smoke report".
// @include setup/request_checks.js
// @include setup/sheet_layout.js
// @include setup/sheet_values.js
const existing = $('Plan smoke reads').first().json.existing;
const byTab = {};
($json.valueRanges || []).forEach((vr, i) => { byTab[existing[i]] = vr.values || []; });
const tabChecks = SHEET_SCHEMA.tabs.map(tab => {
  const headers = (byTab[tab.name] || [[]])[0] || [];
  const ok = existing.includes(tab.name) && JSON.stringify(headers) === JSON.stringify(tab.headers);
  return { name: `tab ${tab.name} exists with its headers`, ok, detail: ok ? '' : existing.includes(tab.name) ? `headers are: ${headers.join(', ')}` : 'tab missing' };
});
const settings = keyValueObject(byTab.Settings || []);
const profile = keyValueObject(byTab.Profile || []);
let keys = [];
try { keys = JSON.parse(profile.cv_placeholders || '[]').map(p => p.key); } catch (e) { keys = []; }
const variants = String(profile.cv_variants || '').split(',').map(s => s.trim()).filter(Boolean);
const profileChecks = [
  { name: 'Profile cv_placeholders is a non-empty list', ok: keys.length > 0, detail: '' },
  { name: 'Profile cv_variants lists at least one CV', ok: variants.length > 0, detail: '' },
];
// Why: Doc ids from the Sheet go into URLs, so anything that is not a Drive id is dropped (the check then fails with "Doc could not be read").
const docId = value => (ID_PATTERN.test(String(value)) ? String(value) : '');
const docs = [{ check: 'fact bank', doc_id: docId(settings.fact_bank_doc) },
  ...variants.map(v => ({ check: `template ${v}`, doc_id: docId(settings[`template_${v}`]) }))];
return docs.map(d => ({ json: { ...d, keys, tab_checks: [...tabChecks, ...profileChecks], models: modelsByRole(byTab.Models || []) } }));
