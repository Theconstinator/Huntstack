// WHY: The answer to a retried build_templates request: the templates that already exist and the cv_placeholders stored in the Profile tab; nothing is written.
//      If the Sheet does not point at them (the earlier attempt died before writing Settings and Profile) it answers 409, not a success.
// UPSTREAM: "Read Settings and Profile (templates)" (both tabs), "Plan template reuse" (existing templates). DOWNSTREAM: "Respond reused templates".
// @include setup/sheet_values.js
const tabs = valuesByTab(['Settings', 'Profile'], $json);
const settings = keyValueObject(tabs.Settings);
let placeholders = [];
try { placeholders = JSON.parse(keyValueObject(tabs.Profile).cv_placeholders || '[]'); } catch (e) { placeholders = []; }
const existing = $('Plan template reuse').first().json.existing;
const unlinked = existing.filter(t => settings[`template_${t.variant}`] !== t.template_doc).map(t => t.variant);
if (!placeholders.length || unlinked.length) {
  return { json: { code: 409, response: { ok: false, error: `templates exist but the Sheet is incomplete (${!placeholders.length ? 'cv_placeholders empty' : 'no Settings row for ' + unlinked.join(', ')}); trash them in Drive and run build_templates again` } } };
}
return { json: { response: { ok: true, reused: true, templates: existing, cv_placeholders: placeholders } } };
