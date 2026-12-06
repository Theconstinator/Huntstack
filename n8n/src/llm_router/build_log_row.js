// WHY: One row per model call in the Log tab, so every cent spent is traceable to a workflow, job and step.
// UPSTREAM: normalize_provider_response.js.
// DOWNSTREAM: "Append to Log" Google Sheets node.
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
