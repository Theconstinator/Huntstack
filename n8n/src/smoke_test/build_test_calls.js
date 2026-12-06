// WHY: Smoke test that proves Sheets access and both model roles work end to end through the LLM Router.
// UPSTREAM: "Settings object", "Read Models". DOWNSTREAM: "LLM Router" sub-workflow.
const settings = $('Settings object').first().json.settings;
const models = {};
for (const it of $('Read Models').all()) models[String(it.json.role).trim()] = it.json;
const schema = {
  type: 'object',
  properties: { reply: { type: 'string' } },
  required: ['reply'],
  additionalProperties: false,
};
return ['fast', 'writer'].map(role => ({
  json: {
    model_cfg: models[role],
    system: 'You are a connectivity test.',
    user: 'Say OK. Put it in the field "reply".',
    schema,
    max_tokens: 50,
    workflow: 'Smoke test',
    job_id: 'test',
    step: `say ok (${role})`,
    cost_so_far: 0,
    cost_cap: settings.cost_cap_per_app,
  },
}));
