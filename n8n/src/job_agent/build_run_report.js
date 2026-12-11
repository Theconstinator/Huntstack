// WHY: One email per run with the counts, total cost and why jobs were parked, so the run can be judged
//      without opening n8n.
// UPSTREAM: "Loop over jobs" done output only (one summary per processed job). Reads stats from normalize_and_filter_jobs.js and select_jobs_to_apply.js.
// DOWNSTREAM: "Send run report?" IF (Settings `run_report_email`, default FALSE), then "Send run report" (Gmail API).
// @include shared/gmail_raw_message.js
// @include shared/optional_node.js
const ctx = firstJson('Load run context').ctx;
const f = firstJson('Normalize and filter jobs').stats || {};
const sel = firstJson('Select jobs to apply').stats || {};
const results = nodeRan('Loop over jobs') ? $input.all().map(i => i.json) : [];
const sums = results.map(r => r.summary || { outcome: 'parked', reason: 'job workflow failed: ' + ((r.error && r.error.message) || r.error || 'unknown'), cost_usd: 0 });
// Why: how many jobs ended with the given outcome.
const count = o => sums.filter(x => x.outcome === o).length;
const jobCost = sums.reduce((a, x) => a + Number(x.cost_usd || 0), 0);
const total = jobCost + Number(f.extract_cost || 0) + Number(sel.score_cost || 0);
const reasons = {};
for (const x of sums.filter(x => x.outcome === 'parked')) reasons[x.reason] = (reasons[x.reason] || 0) + 1;
const tailored = sums.filter(x => Number(x.cost_usd) > 0).length;
const lines = [
  `Job Agent run ${ctx.today}${ctx.settings.dry_run ? ' (dry run: drafts only)' : ''}`, '',
  `Found on job boards: ${f.found || 0}`,
  `New after filters: ${f.new_jobs || 0}, of which re-applications after a rejection: ${f.reapplied || 0}  (dropped: ${JSON.stringify(f.dropped || {})})`,
  `Scored: ${sel.scored || 0}, expired postings dropped: ${sel.expired || 0}, above fit floor: ${sel.above_floor || 0}, selected this run: ${sel.selected || 0} (room left in daily cap: ${sel.room === undefined ? '-' : sel.room})`,
  `Drafted: ${count('drafted')}, applied: ${count('applied')}, queued for browser worker: ${count('queued')}, apply manually: ${count('manual')}, parked: ${count('parked')}, skipped: ${count('skipped')}`,
  '',
  `Cost this run: $${total.toFixed(4)} (extract $${Number(f.extract_cost || 0).toFixed(4)}, scoring $${Number(sel.score_cost || 0).toFixed(4)}, tailoring $${jobCost.toFixed(4)})`,
  `Average per tailored job: $${tailored ? (jobCost / tailored).toFixed(4) : '0'}`,
  '', 'Jobs:', ...sums.map(x => `- [${x.outcome}] ${x.company || '?'}: ${x.title || ''} (fit ${x.fit || '-'}${typeof x.fit_model === 'number' && x.fit_model !== x.fit ? `, model ${x.fit_model}` : ''})${(x.must_haves_missing || []).length ? ' | missing: ' + x.must_haves_missing.join('; ') : ''}${x.reason ? ' | ' + x.reason : ''}${x.cv_link ? ' | ' + x.cv_link : ''}`),
  '', 'Parked reasons:', ...Object.entries(reasons).map(([r, n]) => `- ${n}x ${r}`),
  ...(ctx.scored_tab_missing ? ['', 'Scored tab is missing: every posting was scored again this run. Create it (see sheet_schema.json).'] : []),
  ...(f.page_errors && f.page_errors.length ? ['', 'Source pages that failed:', ...f.page_errors.map(e => '- ' + e)] : []),
  ...(sel.unscored && sel.unscored.length ? ['', 'Jobs that could not be scored:', ...sel.unscored.map(e => '- ' + e)] : []),
];
return [{ json: { raw: buildRawMessage({ to: ctx.settings.notify_email, subject: `Job Agent run ${ctx.today}`, text: lines.join('\n') }) } }];
