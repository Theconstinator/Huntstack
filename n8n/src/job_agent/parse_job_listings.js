// WHY: Turns job board result pages into job records. karriere.at pages are parsed with plain code (free,
//      exact); any other page, or a karriere.at page whose layout changed, goes to the `fast` model instead.
// UPSTREAM: "Fetch source pages" HTTP node (one item per source, same order as list_active_sources.js).
// DOWNSTREAM: "LLM Router (extract jobs)" for pages that need a model; normalize_and_filter_jobs.js reads
//             `parsed_jobs` and `page_errors` from this node's first item.
// @include shared/html_to_text.js
// @include shared/url_parts.js

// Why: karriere.at lists jobs as <li class="m-jobsList__item"> blocks with stable class names.
function parseKarriere(html) {
  const jobs = [];
  for (const block of String(html).split('class="m-jobsList__item"').slice(1)) {
    const link = block.match(/m-jobsListItem__titleLink"[^>]*href="([^"]+)"[^>]*>([^<]+)</);
    if (!link) continue;
    const company = (block.match(/m-jobsListItem__companyName[^>]*>([^<]+)</) || [])[1] || '';
    const locations = [...block.matchAll(/m-jobsListItem__location"[^>]*>([^<]+)</g)].map(m => htmlToText(m[1]));
    const snippet = (block.match(/m-jobListSummary__text[^>]*>([^<]+)</) || [])[1] || '';
    jobs.push({
      company: htmlToText(company), title: htmlToText(link[2]), city: locations[0] || '', locations,
      url: absoluteUrl(link[1], 'https://www.karriere.at/'),
      snippet: htmlToText(snippet).slice(0, 300),
    });
  }
  return jobs;
}

const ctx = $('Load run context').first().json.ctx;
const sources = $('List active sources').all().map(i => i.json.source_url);
const SCHEMA = {
  type: 'object',
  properties: { jobs: { type: 'array', items: { type: 'object', properties: {
    company: { type: 'string' }, title: { type: 'string' }, city: { type: 'string' },
    url: { type: 'string' }, snippet: { type: 'string' } },
    required: ['company', 'title', 'city', 'url', 'snippet'], additionalProperties: false } } },
  required: ['jobs'], additionalProperties: false,
};
const parsed = [], pageErrors = [], llmCalls = [];
$input.all().forEach((it, i) => {
  const url = sources[i];
  const html = it.json.data;
  if (it.json.error || !html) { pageErrors.push(`${url}: ${it.json.error ? (it.json.error.message || 'fetch failed') : 'empty page'}`); return; }
  const jobs = url.includes('karriere.at') ? parseKarriere(html) : [];
  if (jobs.length) { parsed.push(...jobs); return; }
  llmCalls.push({
    model_cfg: ctx.models.fast, system: __PROMPT_SCOUT__,
    user: `Page origin: ${urlOrigin(url)}\n\n${htmlToText(html).slice(0, 40000)}`,
    schema: SCHEMA, max_tokens: 4000,
    workflow: 'Job Agent v0', job_id: '', step: 'extract jobs', cost_so_far: 0, cost_cap: 0,
  });
});
const items = llmCalls.length ? llmCalls.map(c => ({ json: c })) : [{ json: { noop: true } }];
items[0].json.parsed_jobs = parsed;
items[0].json.page_errors = pageErrors;
return items;
