// WHY: Gathers everything one run needs (settings, models, profile, sources, known job ids, reapply ids,
//      rejected CV variants, companies with a recent application, company history, fact bank) into one `ctx` object, so later steps never re-read the Sheet.
// UPSTREAM: "Settings object" and the Read Models / Profile / Sources / Applications / Apply manually /
//           Companies Sheets nodes, plus "Fetch fact bank" (Drive export as text).
// DOWNSTREAM: list_active_sources.js and every later step via $('Load run context').
// @include shared/job_identity.js

// @include shared/optional_node.js
// @include shared/model_rows.js
// @include shared/application_status.js
const settings = $('Settings object').first().json.settings;
const models = modelsFromRows($('Read Models').all());
const profile = {};
for (const r of allJson('Read Profile')) profile[String(r.key).trim()] = r.value;
const sources = allJson('Read Sources').filter(r => r.url && String(r.active).toUpperCase() !== 'FALSE');
const applications = allJson('Read Applications');
const companies = {};
for (const r of allJson('Read Companies')) companies[normCompany(r.company)] = r;
const today = $now.toISODate();
const appliedToday = applications.filter(r => String(r.date).startsWith(today) && !NOT_APPLIED_STATUSES.includes(r.status)).length;

// Why: a posting the agent already handled is skipped, except one whose every application was rejected and whose
//      company was last applied to REAPPLY_AFTER_DAYS ago: it may be tried again under a new id (base id + ~rN),
//      so each application keeps a unique Applications id. best_cv variants that were rejected are avoided later.
const REAPPLY_AFTER_DAYS = 30;
// Why: ids of repeated applications carry a ~rN suffix; the posting identity is the part before it.
const baseId = id => String(id).replace(/~r\d+$/, '');
// Why: whole days between a Sheet date (YYYY-MM-DD...) and today; NaN when the date is missing.
const daysSince = d => (Date.parse(today) - Date.parse(String(d).slice(0, 10))) / 86400000;
const manualRows = allJson('Read Apply manually');
const manualBase = new Set(manualRows.map(r => baseId(r.id || '')).filter(Boolean));
const rowsByBase = {};
for (const r of applications.filter(r => r.id)) (rowsByBase[baseId(r.id)] = rowsByBase[baseId(r.id)] || []).push(r);
const knownIds = new Set(manualBase);
const reapply = {};
const rejectedCvs = {};
for (const [base, rows] of Object.entries(rowsByBase)) {
  const company = normCompany(rows[0].company);
  const cooledDown = daysSince((companies[company] || {}).last_applied) >= REAPPLY_AFTER_DAYS;
  if (rows.every(r => r.status === 'rejected') && cooledDown && !manualBase.has(base)) reapply[base] = `${base}~r${rows.length + 1}`;
  else knownIds.add(base);
}
// Why: no second application to a company within COMPANY_COOLDOWN_DAYS of any Applications or Apply manually row.
//      Same length as REAPPLY_AFTER_DAYS so a rejected company becomes available again at the same moment.
const COMPANY_COOLDOWN_DAYS = REAPPLY_AFTER_DAYS;
const recentCompanies = [...new Set([...applications, ...manualRows]
  .filter(r => r.company && daysSince(r.date) < COMPANY_COOLDOWN_DAYS).map(r => normCompany(r.company)))];
for (const r of applications.filter(r => r.status === 'rejected' && r.best_cv)) {
  const c = normCompany(r.company);
  (rejectedCvs[c] = rejectedCvs[c] || []).push(String(r.best_cv).trim());
}
const factBank = String($('Fetch fact bank').first().json.data || '');
if (!factBank.includes('F01')) throw new Error('Fact bank could not be read (no fact F01 found)');
if (!models.fast || !models.writer) throw new Error('Models tab needs rows for roles "fast" and "writer"');

return [{ json: { ctx: { settings, models, profile, sources, known_ids: [...knownIds], reapply, rejected_cvs: rejectedCvs, recent_companies: recentCompanies, companies, fact_bank: factBank, today, applied_today: appliedToday } } }];
