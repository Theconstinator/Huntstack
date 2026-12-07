// WHY: needs_human, failed, needs_captcha and filled_dry_run jobs are also listed under Apply manually with the worker's note, with the CV link and letter ready.
//      The row keeps the queue date and id, so the daily total still counts the job once.
// UPSTREAM: "Update result row" (this node's input is the written row), "Plan result", "Build result row". DOWNSTREAM: "Needs manual row?" IF.
const plan = $('Plan result').first().json;
if (!plan.manual) return { json: { noop: true } };
const r = plan.row;
return { json: { id: r.id, date: r.date, company: r.company, title: r.title, url: r.url, fit: r.fit,
  reason: `worker ${plan.status}: ${$('Build result row').first().json.worker_note}`.slice(0, 500),
  cv_link: r.cv_link, cover_letter: r.cover_letter, updated_at: $now.toISO() } };
