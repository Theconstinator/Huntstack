// LLM Router: hand back the caller's fields plus one `llm` object. Heavy prompt fields are dropped.
const j = $json;
const {
  system, user, schema, model_cfg, previous_error, retry, text, usage, ok, data, error, error_type,
  model, attempt, cost_usd, router_cost, provider, skip_reason, required, max_tokens, ...rest
} = j;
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
