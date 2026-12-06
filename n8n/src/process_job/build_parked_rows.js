// WHY: A job that could not be finished (quality check, cost cap, an API error) is never lost: it goes to
//      "Apply manually" with the reason, and to Applications with status `parked`.
// UPSTREAM: "Already applied?" false branch (reason from decide_final_version.js), or the error output of
//           any render/send node (step name and message). DOWNSTREAM: "Append parked to Apply manually".
const d = $('Decide final version').item.json;
let reason = d.reason;
if ($json.error) {
  const msg = $json.error.message || $json.error.description || JSON.stringify($json.error);
  reason = `${$prevNode.name} failed: ${String(msg).slice(0, 200)}`;
}
const draft = (d.state.final || d.state.draft);
return [{ json: {
  manual_row: { id: d.job.id, date: d.ctx.today, company: d.job.company, title: d.job.title, url: d.job.url,
    fit: d.job.fit, reason, cv_link: '', cover_letter: draft ? draft.cover_letter : '', updated_at: $now.toISO() },
  app_row: { id: d.job.id, date: d.ctx.today, company: d.job.company, title: d.job.title, url: d.job.url,
    fit: d.job.fit, best_cv: d.job.best_cv, status: 'parked', cv_link: '', cost_usd: Number(d.cost_so_far.toFixed(4)),
    platform: '', attempt: '', reason, cover_letter: '', updated_at: $now.toISO() },
} }];
