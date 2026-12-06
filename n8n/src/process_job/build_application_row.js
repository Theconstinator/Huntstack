// WHY: Records a drafted or sent application in the Applications tab (one status column for later tools).
// UPSTREAM: "Create Gmail draft" or "Send application email". DOWNSTREAM: "Append to Applications".
// @include shared/job_identity.js
const d = $('Name PDF and check company').item.json;
const status = d.ctx.settings.dry_run ? 'drafted' : 'applied';
const company = d.ctx.companies[normCompany(d.job.company)] || {};
return { json: {
  id: d.job.id, date: d.ctx.today, company: d.job.company, title: d.job.title, url: d.job.url, fit: d.job.fit,
  best_cv: d.job.best_cv, status, cv_link: d.cv_link, cost_usd: Number(d.cost_so_far.toFixed(4)),
  platform: 'email', attempt: Number(company.attempts || 0) + 1, reason: d.job.reason,
  cover_letter: d.state.final.cover_letter, updated_at: $now.toISO(),
} };
