// WHY: One trivial model call per role (fast and writer) through the LLM Router, to prove each Models row answers.
// UPSTREAM: "Plan smoke doc checks" (models by role). DOWNSTREAM: "LLM Router (smoke)".
const { models } = $('Plan smoke doc checks').first().json;
const schema = { type: 'object', properties: { reply: { type: 'string' } }, required: ['reply'], additionalProperties: false };
return ['fast', 'writer'].map(role => ({
  json: {
    role, model_cfg: models[role], system: 'You are a connectivity test.', user: 'Say OK. Put it in the field "reply".', schema, max_tokens: 50,
    workflow: 'Huntstack setup', job_id: 'test', step: `smoke ${role}`, cost_so_far: 0, cost_cap: 0,
  },
}));
