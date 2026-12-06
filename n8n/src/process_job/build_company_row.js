// WHY: Counts attempts per company, so the 3-attempt limit and later reapply rules can be enforced.
// UPSTREAM: "Append to Applications". DOWNSTREAM: "Update Companies" (append or update, matched on company).
// @include shared/job_identity.js
const d = $('Name PDF and check company').item.json;
const prev = d.ctx.companies[normCompany(d.job.company)] || {};
return { json: { company: prev.company || d.job.company, attempts: Number(prev.attempts || 0) + 1,
  rejections: Number(prev.rejections || 0), last_applied: d.ctx.today } };
