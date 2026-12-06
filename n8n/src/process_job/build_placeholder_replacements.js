// WHY: Fills every {{PLACEHOLDER}} in the copied CV template with one Google Docs batchUpdate. Bullet fields
//      are joined with newlines so each line becomes its own bullet inside the template's bulleted paragraph.
// UPSTREAM: "Copy CV template" (Drive copy; returns the new doc id) and decide_final_version.js (final text).
// DOWNSTREAM: "Fill CV placeholders" (Docs API), then "Export CV as PDF".
// @include shared/tailoring_rules.js
const d = $('Decide final version').item.json;
const requests = cvPlaceholders(d.ctx).map(p => ({
  replaceAllText: {
    containsText: { text: `{{${p.key}}}`, matchCase: true },
    replaceText: p.bullets ? bulletLines(d.state.final[p.key]).join('\n') : String(d.state.final[p.key] || '').trim(),
  },
}));
return { json: { doc_id: $json.id, body: { requests } } };
