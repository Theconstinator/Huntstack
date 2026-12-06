// WHY: Turns each kept email into one provider-neutral classification request for the `fast` model role.
// UPSTREAM: prefilter_application_emails.js (item = one email, or a noop item), "Read Models".
// DOWNSTREAM: "LLM Router (classify)" (one sub-run per item; noop items pass through without a call).
// @include shared/model_rows.js
if ($json.noop) return { json: $json };
const models = modelsFromRows($('Read Models').all());
if (!models.fast) throw new Error('Models tab needs a row for role "fast"');
const m = $json.msg;
return { json: {
  ...$json,
  model_cfg: models.fast,
  system: __PROMPT_TRIAGE__,
  user: [`From: ${m.from}`, `Subject: ${m.subject}`, '', 'EMAIL TEXT:', m.body || m.snippet].join('\n'),
  schema: {
    type: 'object',
    properties: {
      type: { type: 'string', enum: ['rejection', 'interview_invite', 'acknowledgement', 'request_for_info', 'other'] },
      company: { type: 'string' }, role: { type: 'string' },
    },
    required: ['type', 'company', 'role'], additionalProperties: false,
  },
  max_tokens: 150,
  workflow: 'Inbox triage', job_id: m.gmail_id, step: 'classify email', cost_so_far: 0, cost_cap: 0,
} };
