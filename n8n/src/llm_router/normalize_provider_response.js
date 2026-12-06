// WHY: Reads any provider's response into one shape, prices the call, removes banned characters and
//      checks the JSON answer, so callers never handle provider differences.
// UPSTREAM: "Call <provider>" HTTP nodes (success or error output) and the skip path of "Provider".
// DOWNSTREAM: build_log_row.js (cost log), then the retry check.
const ctx = $('Build request').item.json;
const cfg = ctx.model_cfg || {};
const r = $json;
const p = ctx.provider;
let text = '', inT = 0, outT = 0, cr = 0, cw = 0, error = '', errType = '';

if (p === 'skip') {
  error = ctx.skip_reason || 'skipped'; errType = 'skip';
} else if (r.error) {
  const e = r.error;
  error = 'HTTP: ' + String(e.message || e.description || JSON.stringify(e)).slice(0, 500); errType = 'http';
} else if (p === 'anthropic') {
  text = (r.content || []).filter(b => b.type === 'text').map(b => b.text).join('');
  const u = r.usage || {};
  inT = u.input_tokens || 0; outT = u.output_tokens || 0;
  cr = u.cache_read_input_tokens || 0; cw = u.cache_creation_input_tokens || 0;
  if (r.stop_reason === 'max_tokens') { error = 'answer cut off at max_tokens'; errType = 'invalid'; }
  if (r.stop_reason === 'refusal') { error = 'model refused'; errType = 'refusal'; }
} else if (p === 'openai' || p === 'openrouter') {
  const c = (r.choices || [])[0] || {};
  text = (c.message && c.message.content) || '';
  const u = r.usage || {};
  cr = (u.prompt_tokens_details && u.prompt_tokens_details.cached_tokens) || 0;
  inT = (u.prompt_tokens || 0) - cr; outT = u.completion_tokens || 0;
  if (c.finish_reason === 'length') { error = 'answer cut off at max_tokens'; errType = 'invalid'; }
} else if (p === 'gemini') {
  const c = (r.candidates || [])[0] || {};
  text = ((c.content && c.content.parts) || []).map(x => x.text || '').join('');
  const u = r.usageMetadata || {};
  cr = u.cachedContentTokenCount || 0;
  inT = (u.promptTokenCount || 0) - cr; outT = (u.candidatesTokenCount || 0) + (u.thoughtsTokenCount || 0);
  if (c.finishReason === 'MAX_TOKENS') { error = 'answer cut off at max_tokens'; errType = 'invalid'; }
}

const price = k => Number(cfg[k] || 0);
const cost = (inT * price('input_usd_mtok') + outT * price('output_usd_mtok')
  + cr * price('cache_read_usd_mtok') + cw * price('cache_write_usd_mtok')) / 1e6;

// House style: no em dashes or middle dots in generated text.
text = text.replace(/\s*—\s*/g, ', ').replace(/\s*·\s*/g, ', ');

let data = null;
if (!error) {
  try {
    let s = text.trim().replace(/^```(?:json)?\s*/i, '').replace(/```\s*$/, '');
    const a = s.indexOf('{'), b = s.lastIndexOf('}');
    if (a >= 0 && b > a) s = s.slice(a, b + 1);
    data = JSON.parse(s);
    const missing = ((ctx.schema || {}).required || []).filter(f => data[f] === undefined || data[f] === null);
    if (missing.length) { error = 'missing fields: ' + missing.join(', '); errType = 'invalid'; }
  } catch (e) {
    error = 'not valid JSON: ' + e.message; errType = 'invalid';
  }
}

const ok = !error;
const { req, ...rest } = ctx;
return {
  json: {
    ...rest,
    ok, data: ok ? data : null, text, error, error_type: errType,
    model: `${p}:${cfg.model || ''}`,
    usage: { input: inT, output: outT, cache_read: cr, cache_write: cw },
    cost_usd: cost,
    cost_so_far: Number(ctx.cost_so_far || 0) + cost,
    router_cost: Number(ctx.router_cost || 0) + cost,
    retry: !ok && errType === 'invalid' && Number(ctx.attempt) < 2,
    previous_error: error,
  },
};
