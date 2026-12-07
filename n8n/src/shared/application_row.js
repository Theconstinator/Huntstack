// WHY: One definition of an Applications row for a job whose tailored CV is ready, so the email path and the portal (browser worker)
//      path write the same columns. Included at build time.
// UPSTREAM: none (pure function over the item of "Name PDF and check company").
// DOWNSTREAM: process_job/build_application_row.js (email), process_job/build_queued_portal_row.js (portal).
// @include shared/job_identity.js

// Why: `d` is the "Name PDF and check company" item; `extra` adds path-specific columns (apply_url, cv_doc_id for the portal path).
function applicationRow(d, status, platform, extra) {
  const company = d.ctx.companies[normCompany(d.job.company)] || {};
  return {
    id: d.job.id, date: d.ctx.today, company: d.job.company, title: d.job.title, url: d.job.url, fit: d.job.fit,
    best_cv: d.job.best_cv, status, cv_link: d.cv_link, cost_usd: Number(d.cost_so_far.toFixed(4)),
    platform, attempt: Number(company.attempts || 0) + 1, reason: d.job.reason,
    cover_letter: d.state.final.cover_letter, updated_at: $now.toISO(), ...extra,
  };
}
