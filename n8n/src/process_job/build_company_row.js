// WHY: Counts attempts per company; attempts feed the Applications `attempt` column and `last_applied` feeds the re-apply-after-rejection check.
// UPSTREAM: "Append to Applications" (email path) or "Append queued to Applications" (portal path). DOWNSTREAM: "Update Companies" (append or update, matched on company).
// @include shared/job_identity.js
const d = $('Name PDF and check company').item.json;
const prev = d.ctx.companies[normCompany(d.job.company)] || {};
return { json: { company: prev.company || d.job.company, attempts: Number(prev.attempts || 0) + 1,
  rejections: Number(prev.rejections || 0), last_applied: d.ctx.today } };
