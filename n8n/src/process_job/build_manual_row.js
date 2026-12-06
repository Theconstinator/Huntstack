// WHY: Jobs without an email address go to the "Apply manually" tab with the tailored CV and letter ready.
// UPSTREAM: "Apply by email?" false branch. DOWNSTREAM: "Append to Apply manually".
const d = $json;
return { json: {
  id: d.job.id, date: d.ctx.today, company: d.job.company, title: d.job.title, url: d.job.url, fit: d.job.fit,
  reason: 'needs portal or LinkedIn', cv_link: d.cv_link, cover_letter: d.state.final.cover_letter, updated_at: $now.toISO(),
} };
