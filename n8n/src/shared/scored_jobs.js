// WHY: The Scored tab remembers every job already scored, so below-floor postings are not scored (and paid for) again every hour.
//      One definition of "scored recently" and of the row layout, shared by the reader and the writer.
// UPSTREAM: none (pure functions). DOWNSTREAM: job_agent/load_run_context.js (recentlyScoredIds, daysSince), job_agent/select_jobs_to_apply.js (scoredRow).

// Why: whole days between a Sheet date (YYYY-MM-DD...) and today; NaN when the date is missing.
const daysSince = (date, today) => (Date.parse(today) - Date.parse(String(date).slice(0, 10))) / 86400000;

// Why: default window when Settings rescore_after_days is blank or not a number.
const DEFAULT_RESCORE_AFTER_DAYS = 30;

// Why: ids scored less than `days` days before `today` (YYYY-MM-DD); rows without id or a readable date count as not scored, so they are re-scored.
function recentlyScoredIds(rows, today, days) {
  const window = days === '' || days === undefined || days === null || isNaN(Number(days)) ? DEFAULT_RESCORE_AFTER_DAYS : Number(days);
  const ids = [];
  for (const r of rows || []) {
    if (r.id && daysSince(r.scored_at || '', today) < window) ids.push(String(r.id));
  }
  return ids;
}

// Why: one Scored row per job that was really scored or found expired; `fit` is empty for expired ones.
//      Column names equal the sheet headers, so the Sheets node maps them automatically.
function scoredRow(job, fit, today) {
  return { id: job.id, scored_at: today, fit: fit === undefined ? '' : fit, title: job.title, company: job.company, url: job.url };
}
