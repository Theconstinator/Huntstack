// WHY: Gathers everything one run needs (settings, models, profile, sources, known job ids, reapply ids,
//      rejected CV variants, company history, fact bank) into one `ctx` object, so later steps never re-read the Sheet.
// UPSTREAM: "Settings object" and the Read Models / Profile / Sources / Applications / Apply manually /
//           Companies / Scored Sheets nodes, plus "Fetch fact bank" (Drive export as text).
// DOWNSTREAM: list_active_sources.js and every later step via $('Load run context').
// @include shared/job_identity.js
// @include shared/scored_jobs.js

// @include shared/optional_node.js
// @include shared/model_rows.js
// @include shared/application_status.js
const today = $now.toISODate();
const settings = $('Settings object').first().json.settings;
const models = modelsFromRows($('Read Models').all());
const profile = {};
for (const r of allJson('Read Profile')) profile[String(r.key).trim()] = r.value;
const sources = allJson('Read Sources').filter(r => r.url && String(r.active).toUpperCase() !== 'FALSE');
const applications = allJson('Read Applications');
// Why: a Sheet without the Scored tab (made before this tab existed) must not break the run: the read errors, so no memory is used and a note goes to the run report.
const scoredRows = allJson('Read Scored');
const scoredTabMissing = scoredRows.some(r => r.error && !r.id);
const scoredIds = recentlyScoredIds(scoredRows, today, settings.rescore_after_days);
const companies = {};
for (const r of allJson('Read Companies')) companies[normCompany(r.company)] = r;
// Why: daily total counts both tabs; room = daily_cap minus it.
const manualRows = allJson('Read Apply manually');
const appliedToday = countAppliedToday(applications, manualRows, today);

// Why: a posting the agent already handled is skipped, except one whose every application was rejected and whose
//      company was last applied to REAPPLY_AFTER_DAYS ago: it may be tried again under a new id (base id + ~rN),
//      so each application keeps a unique Applications id. best_cv variants that were rejected are avoided later.
const REAPPLY_AFTER_DAYS = 30;
// Why: ids of repeated applications carry a ~rN suffix; the posting identity is the part before it.
const baseId = id => String(id).replace(/~r\d+$/, '');
const manualBase = new Set(manualRows.map(r => baseId(r.id || '')).filter(Boolean));
const rowsByBase = {};
for (const r of applications.filter(r => r.id)) (rowsByBase[baseId(r.id)] = rowsByBase[baseId(r.id)] || []).push(r);
const knownIds = new Set(manualBase);
const reapply = {};
const rejectedCvs = {};
for (const [base, rows] of Object.entries(rowsByBase)) {
  const company = normCompany(rows[0].company);
  const cooledDown = daysSince((companies[company] || {}).last_applied, today) >= REAPPLY_AFTER_DAYS;
  if (rows.every(r => r.status === 'rejected') && cooledDown && !manualBase.has(base)) reapply[base] = `${base}~r${rows.length + 1}`;
  else knownIds.add(base);
}
for (const r of applications.filter(r => r.status === 'rejected' && r.best_cv)) {
  const c = normCompany(r.company);
  (rejectedCvs[c] = rejectedCvs[c] || []).push(String(r.best_cv).trim());
}
const factBank = String($('Fetch fact bank').first().json.data || '');
if (!factBank.includes('F01')) throw new Error('Fact bank could not be read (no fact F01 found)');
if (!models.fast || !models.writer) throw new Error('Models tab needs rows for roles "fast" and "writer"');

return [{ json: { ctx: { settings, models, profile, sources, known_ids: [...knownIds], scored_ids: scoredIds, scored_tab_missing: scoredTabMissing, reapply, rejected_cvs: rejectedCvs, companies, fact_bank: factBank, today, room: Math.max(0, settings.daily_cap - appliedToday) } } }];
