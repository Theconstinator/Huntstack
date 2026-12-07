// WHY: Writes the template Doc ids (Settings template_<variant>) and the proposed Profile rows (cv_placeholders, cv_variants,
//      scoring_profile, allowed_titles), and prepares the answer with what was replaced and what was missing per CV.
// UPSTREAM: "Plan CV edits", "Create template Doc", "Edit template Doc" (same order), "Plan templates" (profile drafts),
//           "Read key columns (templates)" (Settings and Profile column A).
// DOWNSTREAM: "Write template settings", "List created templates", "Mark template Doc done", then "Respond build_templates" (reads `response`).
// @include setup/sheet_values.js
// @include setup/template_rules.js
const plans = $('Plan CV edits').all().map(i => i.json);
const docs = $('Create template Doc').all().map(i => i.json);
const edits = $('Edit template Doc').all().map(i => i.json);
const profile = $('Plan templates').first().json.profile;
const placeholders = $('Plan templates').first().json.placeholders;
const writes = [];
const templates = plans.map((plan, i) => {
  writes.push({ tab: 'Settings', key: `template_${plan.variant}`, value: docs[i].id });
  const outcome = plan.fallback
    ? { replaced_keys: placeholders.map(p => p.key), missing_spans: [] }
    : templateOutcome(plan.plan, edits[i].replies || []);
  return { variant: plan.variant, template_doc: docs[i].id, fallback: plan.fallback, ...outcome };
});
for (const key of ['cv_placeholders', 'cv_variants', 'scoring_profile', 'allowed_titles']) writes.push({ tab: 'Profile', key, value: profile[key] });
return {
  json: {
    values_body: planKeyValueWrites(valuesByTab(['Settings', 'Profile'], $json), writes),
    response: { ok: true, templates, cv_placeholders: placeholders, truncated_cvs: $('Plan templates').first().json.truncated },
  },
};
