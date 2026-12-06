// WHY: One definition of which tracker statuses mean "we did not actually apply", so the job run, the triage and
//      the evening summary count applications the same way. Included at build time.
// UPSTREAM: none (constant). DOWNSTREAM: job_agent/load_run_context.js, evening_summary/plan_evening_summary.js,
//           inbox_triage/plan_triage_actions.js.

// Why: parked jobs were not applied to; every other status (acknowledged, rejected, interview...) was.
const NOT_APPLIED_STATUSES = ['parked'];
