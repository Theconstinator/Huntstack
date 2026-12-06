// WHY: Hands back the caller's own fields plus one `llm` object, and drops the heavy prompt fields.
// UPSTREAM: "Retry?" false branch, or "Provider" for noop items. DOWNSTREAM: the calling workflow.
const j = $json;
const {
  system, user, schema, model_cfg, previous_error, retry, text, usage, ok, data, error, error_type,
  model, attempt, cost_usd, router_cost, provider, skip_reason, max_tokens, noop, req, ...rest
} = j;
if (provider === 'noop') {
  return { json: { ...rest, llm: { ok: false, data: null, error: 'no call needed', error_type: 'noop', cost_usd: 0 } } };
}
return {
  json: {
    ...rest,
    llm: {
      ok, data, error, error_type, model, attempts: attempt,
      cost_usd: Number(router_cost.toFixed(6)),
      raw_text: ok ? '' : String(text || '').slice(0, 2000),
    },
  },
};
