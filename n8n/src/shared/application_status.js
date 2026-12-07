// WHY: One definition of which tracker statuses mean "we did not actually apply". The job run's daily total counts
//      both tabs (countAppliedToday), while the evening summary lists Applications rows. Included at build time.
// UPSTREAM: none (constant). DOWNSTREAM: job_agent/load_run_context.js (also countAppliedToday), evening_summary/plan_evening_summary.js,
//           inbox_triage/plan_triage_actions.js.

// Why: parked jobs were not applied to; every other status (acknowledged, rejected, interview...) was.
const NOT_APPLIED_STATUSES = ['parked'];

// Why: the daily total counts tailored applications of both tabs: today's non-parked Applications rows plus today's
//      Apply manually rows (applied by hand); a job in both tabs (parked jobs are written to both) counts once, by id.
function countAppliedToday(applications, manualRows, today) {
  const ids = new Set();
  let noId = 0;
  const add = r => { if (r.id) ids.add(String(r.id)); else noId++; };
  applications.filter(r => String(r.date).startsWith(today) && !NOT_APPLIED_STATUSES.includes(r.status)).forEach(add);
  manualRows.filter(r => String(r.date).startsWith(today)).forEach(add);
  return ids.size + noId;
}
