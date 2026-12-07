// WHY: Keeps jobs at or above fit_floor, best first, up to what is left of today's daily_cap, with at most one
//      job per company and none for a company with an Applications or Apply manually row in the last 30 days
//      (ctx.recent_companies). Jobs above the floor beyond the cap are not stored; they come back and are scored again next run.
// UPSTREAM: "LLM Router (score)". DOWNSTREAM: "Any selected?" IF, then "Loop over jobs" -> "Process one job".
//           build_run_report.js reads `stats` from item 0.
// @include shared/job_identity.js
const ctx = $('Load run context').first().json.ctx;
const s = ctx.settings;
let scoreCost = 0;
const scored = [], unscored = [];
for (const it of $input.all()) {
  const { job, llm, cost_so_far } = it.json;
  scoreCost += (llm && llm.cost_usd) || 0;
  if (!llm || !llm.ok) { unscored.push(`${job.company}: ${llm ? llm.error : 'no result'}`); continue; }
  const d = llm.data;
  // Only accept an application address that really appears in the posting text.
  const email = String(d.apply_email || '').trim().toLowerCase();
  scored.push({ ...job, fit: Number(d.fit), best_cv: d.best_cv, language: d.language, reason: d.reason,
    must_haves_missing: Array.isArray(d.must_haves_missing) ? d.must_haves_missing : [],
    apply_email: job.emails_in_posting.includes(email) ? email : '', cost_so_far: Number(cost_so_far || 0) });
}
const above = scored.filter(j => j.fit >= s.fit_floor).sort((a, b) => b.fit - a.fit);
const room = Math.max(0, s.daily_cap - ctx.applied_today);
// Why: company cooldown; the first (best) job per company wins, later ones in this run are skipped.
const blocked = new Set(ctx.recent_companies);
const eligible = [];
let cooldownSkipped = 0;
for (const j of above) {
  const c = normCompany(j.company);
  if (blocked.has(c)) { cooldownSkipped++; continue; }
  blocked.add(c);
  eligible.push(j);
}
const selected = eligible.slice(0, room);
const stats = { scored: scored.length, unscored, above_floor: above.length, cooldown_skipped: cooldownSkipped, selected: selected.length, room, score_cost: scoreCost };
if (!selected.length) return [{ json: { noop: true, stats } }];
const jobCtx = { settings: s, models: ctx.models, profile: ctx.profile, fact_bank: ctx.fact_bank, companies: ctx.companies, today: ctx.today };
return selected.map((job, i) => ({ json: i === 0 ? { job, ctx: jobCtx, stats } : { job, ctx: jobCtx } }));
