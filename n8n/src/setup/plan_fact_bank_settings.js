// WHY: Writes the fact bank Doc id to Settings fact_bank_doc (in place if the key row exists) and prepares the answer; also used when a
//      retried request found its fact bank already created.
// UPSTREAM: "Create fact bank Doc" and "Plan fact bank doc" (new Doc) or "Find fact bank by request" (the finished Doc of an earlier attempt, fact count in its tags),
//           "Read key columns (fact bank)" (Settings and Profile column A).
// DOWNSTREAM: "Write fact bank setting", then "Respond build_fact_bank" (reads `response`).
// @include shared/optional_node.js
// @include setup/sheet_values.js
const created = firstJson('Create fact bank Doc').id;
const found = firstJson('Find fact bank by request').files.find(f => f.appProperties.huntstack_done === '1') || {};
const planned = firstJson('Plan fact bank doc');
const docId = created || found.id;
const response = created
  ? { ok: true, fact_bank_doc: docId, facts: planned.facts, unverified: planned.unverified, truncated_cvs: planned.truncated }
  : { ok: true, fact_bank_doc: docId, facts: Number(found.appProperties.huntstack_facts), reused: true };
return {
  json: {
    values_body: planKeyValueWrites(valuesByTab(['Settings', 'Profile'], $json), [{ tab: 'Settings', key: 'fact_bank_doc', value: docId }]),
    response,
  },
};
