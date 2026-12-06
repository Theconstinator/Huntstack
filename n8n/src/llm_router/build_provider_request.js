// WHY: Turns a provider-neutral model request into the HTTP call for the provider named in the Models tab,
//      so no workflow ever depends on one AI vendor. Also enforces the per-job cost cap before any call.
// UPSTREAM: any workflow calling the "LLM Router" sub-workflow (fields: model_cfg, system, user, schema,
//           max_tokens, workflow, job_id, step, cost_so_far, cost_cap; noop=true skips the call).
// DOWNSTREAM: "Provider" switch -> one "Call <provider>" HTTP node, or straight to the end for skip/noop.
const j = $json;
// Caller has nothing to ask this time: pass straight through without a call or a Log row.
if (j.noop) return { json: { ...j, provider: 'noop' } };
const cfg = j.model_cfg || {};
const attempt = j.retry ? Number(j.attempt || 1) + 1 : Number(j.attempt || 1);
const costSoFar = Number(j.cost_so_far || 0);
const cap = Number(j.cost_cap || 0);
const provider = String(cfg.provider || '').toLowerCase().trim();
const out = { ...j, attempt, retry: false, cost_so_far: costSoFar, router_cost: Number(j.router_cost || 0), provider };

if (cap > 0 && costSoFar >= cap) {
  return { json: { ...out, provider: 'skip', skip_reason: `cost cap reached (${costSoFar.toFixed(4)} >= ${cap})` } };
}

let params = {};
try { params = cfg.params_json ? JSON.parse(cfg.params_json) : {}; } catch (e) { params = {}; }

const system = String(j.system || '') + '\n\nAnswer with one JSON object only. No prose, no code fences.';
let user = String(j.user || '');
if (attempt > 1 && j.previous_error) {
  user += `\n\nYour previous answer was rejected: ${j.previous_error}\nReturn the corrected JSON only.`;
}
const maxTokens = Number(j.max_tokens || 1000);
const schema = j.schema || null;
let req;

if (provider === 'anthropic') {
  const body = {
    model: cfg.model,
    max_tokens: maxTokens,
    // Long, repeated context goes in system; cached so repeat calls are cheap.
    system: [{ type: 'text', text: system, cache_control: { type: 'ephemeral' } }],
    messages: [{ role: 'user', content: user }],
  };
  for (const [k, v] of Object.entries(params)) {
    body[k] = k === 'output_config' ? { ...(body.output_config || {}), ...v } : v;
  }
  if (schema) body.output_config = { ...(body.output_config || {}), format: { type: 'json_schema', schema } };
  req = { url: 'https://api.anthropic.com/v1/messages', body };
} else if (provider === 'openai' || provider === 'openrouter') {
  const body = {
    model: cfg.model,
    messages: [{ role: 'system', content: system }, { role: 'user', content: user }],
    response_format: schema
      ? { type: 'json_schema', json_schema: { name: 'output', strict: true, schema } }
      : { type: 'json_object' },
    ...params,
  };
  if (provider === 'openai') body.max_completion_tokens = maxTokens; else body.max_tokens = maxTokens;
  req = {
    url: provider === 'openai' ? 'https://api.openai.com/v1/chat/completions' : 'https://openrouter.ai/api/v1/chat/completions',
    body,
  };
} else if (provider === 'gemini') {
  const body = {
    systemInstruction: { parts: [{ text: system }] },
    contents: [{ role: 'user', parts: [{ text: user }] }],
    generationConfig: { maxOutputTokens: maxTokens, responseMimeType: 'application/json', ...(params.generationConfig || {}) },
  };
  req = { url: `https://generativelanguage.googleapis.com/v1beta/models/${cfg.model}:generateContent`, body };
} else {
  return { json: { ...out, provider: 'skip', skip_reason: `unknown provider "${provider}" in Models tab` } };
}

return { json: { ...out, req } };
