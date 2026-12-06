// LLM Router: one row per model call for the Log tab.
const j = $json;
return {
  json: {
    time: $now.toISO(),
    workflow: j.workflow || '',
    job_id: j.job_id || '',
    step: (j.step || '') + (Number(j.attempt) > 1 ? ' (retry)' : ''),
    model: j.model,
    input_tokens: j.usage.input,
    output_tokens: j.usage.output,
    cost_usd: Number(j.cost_usd.toFixed(6)),
    note: j.ok ? 'ok' : `${j.error_type}: ${j.error}`.slice(0, 300),
    cache_read_tokens: j.usage.cache_read,
    cache_write_tokens: j.usage.cache_write,
  },
};
