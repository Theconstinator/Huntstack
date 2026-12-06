// WHY: Applies the hard rules before any money is spent on scoring: location (allowed_cities), excluded keywords and companies,
//      companies already tried 3 times, jobs already applied to or listed, and duplicates within the run.
// UPSTREAM: parse_job_listings.js (parsed_jobs) and "LLM Router (extract jobs)" (llm.data.jobs).
// DOWNSTREAM: "Any new jobs?" IF node, then "Fetch job pages". build_run_report.js reads `stats` from item 0.
// @include shared/job_identity.js
const ctx = $('Load run context').first().json.ctx;
const meta = $('Parse job listings').first().json;
const all = [...(meta.parsed_jobs || [])];
let extractCost = 0;
for (const it of $input.all()) {
  const l = it.json.llm;
  if (!l) continue;
  extractCost += l.cost_usd || 0;
  if (l.ok && l.data && Array.isArray(l.data.jobs)) all.push(...l.data.jobs);
}
// Why: settings hold comma-separated lists; split into trimmed lowercase entries.
const list = s => String(s || '').split(',').map(x => x.trim().toLowerCase()).filter(Boolean);
const badWords = list(ctx.settings.excluded_keywords);
const badCompanies = list(ctx.settings.excluded_companies).map(normCompany);
const known = new Set(ctx.known_ids);
const seen = new Set();
const allowedCities = list(ctx.settings.allowed_cities);
// Why: a posting can list several places; keep it if any is in allowed_cities and file it under that city.
const cityInArea = j => (j.locations && j.locations.length ? j.locations : [j.city]).find(c => allowedCities.includes(normCity(c)));
const dropped = { outside_area: 0, excluded_keyword: 0, excluded_company: 0, three_attempts: 0, already_handled: 0, duplicate: 0 };
const kept = [];
for (const j of all) {
  if (!j.company || !j.title || !j.url) continue;
  if (allowedCities.length) {
    const city = cityInArea(j);
    if (!city) { dropped.outside_area++; continue; }
    j.city = city;
  }
  const id = jobId(j);
  const text = `${j.title} ${j.snippet || ''}`.toLowerCase();
  const comp = normCompany(j.company);
  if (badWords.some(w => text.includes(w))) { dropped.excluded_keyword++; continue; }
  if (badCompanies.some(c => c && comp.includes(c))) { dropped.excluded_company++; continue; }
  if (Number((ctx.companies[comp] || {}).attempts || 0) >= 3) { dropped.three_attempts++; continue; }
  if (known.has(id)) { dropped.already_handled++; continue; }
  if (seen.has(id)) { dropped.duplicate++; continue; }
  seen.add(id);
  kept.push({ ...j, id });
}
const stats = { found: all.length, new_jobs: kept.length, dropped, extract_cost: extractCost, page_errors: meta.page_errors || [] };
if (!kept.length) return [{ json: { noop: true, stats } }];
return kept.map((job, i) => ({ json: i === 0 ? { job, stats } : { job } }));
