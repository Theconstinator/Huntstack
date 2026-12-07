// WHY: Jobs with neither an apply email nor a channel the browser worker can automate go to the "Apply manually" tab with the
//      tailored CV and letter ready; the reason names the channel (workday, linkedin, unknown ...).
// UPSTREAM: "Portal channel?" false branch. DOWNSTREAM: "Append to Apply manually".
const d = $json;
return { json: {
  id: d.job.id, date: d.ctx.today, company: d.job.company, title: d.job.title, url: d.job.url, fit: d.job.fit,
  reason: `no apply email; channel: ${d.job.channel || 'unknown'}`, cv_link: d.cv_link, cover_letter: d.state.final.cover_letter, updated_at: $now.toISO(),
} };
