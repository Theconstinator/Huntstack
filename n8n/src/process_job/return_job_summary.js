// WHY: Every path ends here so the Job Agent loop gets one summary per job for the run report.
// UPSTREAM: "Already applied?" true branch (duplicate), "Update Companies" (email and queued-portal paths), "Append to Apply manually" (manual path) or
//           "Append parked to Applications" (parked path). DOWNSTREAM: "Loop over jobs" in Job Agent v0.
// @include shared/optional_node.js
const d = $('Decide final version').first().json;
const base = { id: d.job.id, company: d.job.company, title: d.job.title, fit: d.job.fit, fit_model: d.job.fit_model, must_haves_missing: d.job.must_haves_missing, cost_usd: Number(d.cost_so_far || 0) };
let summary;
if (d.state.duplicate) {
  summary = { ...base, outcome: 'skipped', cv_link: '', reason: 'already applied' };
} else if (nodeRan('Build application row')) {
  const r = $('Build application row').first().json;
  summary = { ...base, outcome: r.status, cv_link: r.cv_link, reason: '' };
} else if (nodeRan('Build queued portal row')) {
  const r = $('Build queued portal row').first().json;
  summary = { ...base, outcome: 'queued', cv_link: r.cv_link, reason: `channel: ${r.platform}` };
} else if (nodeRan('Build manual row')) {
  const r = $('Build manual row').first().json;
  summary = { ...base, outcome: 'manual', cv_link: r.cv_link, reason: r.reason };
} else {
  summary = { ...base, outcome: 'parked', cv_link: '', reason: $('Build parked rows').first().json.manual_row.reason };
}
return [{ json: { summary } }];
