// WHY: Counts and drops expired postings (flagged by extract_job_descriptions.js), adjusts the model's fit in code
//      (missing must-haves, core stack missing), accepts an application email only when the posting asks for it,
//      then keeps jobs at or above fit_floor, best first, up to min(what is left of today's daily_cap, run_cap)
//      (volume mode: no per-company limits). Also returns `scored_rows` (below-floor and expired jobs) for the Scored tab. Jobs above the floor beyond the cap are not stored; they come back and are scored again next run.
// UPSTREAM: "LLM Router (score)" (expired jobs arrive as noop items with job.expired); TECH_TERMS and mentionsTech from shared/tech_terms.js.
// DOWNSTREAM: "Build scored rows" (reads scored_rows from item 0), "Any selected?" IF, then "Loop over jobs" -> "Process one job". build_run_report.js reads `stats` from item 0.
// @include shared/tech_terms.js
// @include shared/scored_jobs.js
// Why: the model scores 72-82 even with hard requirements missing, so the penalty is enforced here:
//      15 points per missing must-have (at most 3 counted), and a cap of 35 when a known technology term
//      (TECH_TERMS) appears both in a missing item and in the job title (the core stack is missing).
function adjustedFit(fitModel, missing, title) {
  const coreMissing = TECH_TERMS.some(t => mentionsTech(String(title || ''), t) && missing.some(m => mentionsTech(String(m), t)));
  const fit = Math.max(0, fitModel - 15 * Math.min(missing.length, 3));
  return coreMissing ? Math.min(fit, 35) : fit;
}

// Why: an address only counts as an application address when the posting asks for it, i.e. it appears within
//      200 characters after an application phrase; a contact person's email elsewhere in the text must not trigger an email application.
//      Both patterns are lowercase and run on the lowercased text.
const APPLY_PHRASES = /bewerbung|bewerben|senden sie|schicken sie|per e-?mail an|send your application|apply by e-?mail|application to/g;
// Why: when the posting sends applicants to a portal, the portal wins over email.
const PORTAL_PHRASES = /über (?:unser(?:e|en)?|das) (?:online[- ])?bewerbungsportal|online bewerben|(?:via|through|on) our (?:careers? )?(?:portal|careers? (?:page|site))/;
function applyEmailAllowed(email, text) {
  const lower = text.toLowerCase();
  if (!email || PORTAL_PHRASES.test(lower)) return false;
  for (const m of lower.matchAll(APPLY_PHRASES)) {
    if (lower.slice(m.index, m.index + m[0].length + 200).includes(email)) return true;
  }
  return false;
}

const ctx = $('Load run context').first().json.ctx;
const s = ctx.settings;
let scoreCost = 0;
const scored = [], unscored = [];
let expired = 0;
const scoredRowsOut = [];
for (const it of $input.all()) {
  const { job, llm, cost_so_far } = it.json;
  scoreCost += (llm && llm.cost_usd) || 0;
  if (job.expired) { expired++; scoredRowsOut.push(scoredRow(job, undefined, ctx.today)); continue; }
  if (!llm || !llm.ok) { unscored.push(`${job.company}: ${llm ? llm.error : 'no result'}`); continue; }
  const d = llm.data;
  const missing = Array.isArray(d.must_haves_missing) ? d.must_haves_missing : [];
  // Only accept an application address that is in the posting and that the posting asks applicants to use.
  const email = String(d.apply_email || '').trim().toLowerCase();
  scored.push({ ...job, fit: adjustedFit(Number(d.fit), missing, job.title), fit_model: Number(d.fit), best_cv: d.best_cv, language: d.language, reason: d.reason,
    must_haves_missing: missing,
    apply_email: job.emails_in_posting.includes(email) && applyEmailAllowed(email, job.description) ? email : '', cost_so_far: Number(cost_so_far || 0) });
}
const above = scored.filter(j => j.fit >= s.fit_floor).sort((a, b) => b.fit - a.fit);
// Why: hourly top-up runs take at most run_cap jobs (default 8) so the daily cap fills gradually.
const runCap = Number(s.run_cap) > 0 ? Number(s.run_cap) : 8;
// Why: only below-floor jobs are remembered; above-floor jobs either get an Applications row or must come back when the cap leaves them out.
for (const j of scored.filter(j => j.fit < s.fit_floor)) scoredRowsOut.push(scoredRow(j, j.fit, ctx.today));
const selected = above.slice(0, Math.min(ctx.room, runCap));
const stats = { scored: scored.length, unscored, expired, above_floor: above.length, selected: selected.length, room: ctx.room, score_cost: scoreCost };
if (!selected.length) return [{ json: { noop: true, stats, scored_rows: scoredRowsOut } }];
const jobCtx = { settings: s, models: ctx.models, profile: ctx.profile, fact_bank: ctx.fact_bank, companies: ctx.companies, today: ctx.today };
return selected.map((job, i) => ({ json: i === 0 ? { job, ctx: jobCtx, stats, scored_rows: scoredRowsOut } : { job, ctx: jobCtx } }));
