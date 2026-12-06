// WHY: Gathers everything one run needs (settings, models, profile, sources, known job ids, company
//      history, fact bank) into one `ctx` object, so later steps never re-read the Sheet.
// UPSTREAM: "Settings object" and the Read Models / Profile / Sources / Applications / Apply manually /
//           Companies Sheets nodes, plus "Fetch fact bank" (Drive export as text).
// DOWNSTREAM: list_active_sources.js and every later step via $('Load run context').
// @include shared/job_identity.js

// @include shared/optional_node.js
const settings = $('Settings object').first().json.settings;
const models = {};
for (const r of allJson('Read Models')) models[String(r.role).trim()] = r;
const profile = {};
for (const r of allJson('Read Profile')) profile[String(r.key).trim()] = r.value;
const sources = allJson('Read Sources').filter(r => r.url && String(r.active).toUpperCase() !== 'FALSE');
const applications = allJson('Read Applications');
const knownIds = [...applications, ...allJson('Read Apply manually')].map(r => String(r.id || '')).filter(Boolean);
const companies = {};
for (const r of allJson('Read Companies')) companies[normCompany(r.company)] = r;
const today = $now.toISODate();
const appliedToday = applications.filter(r => String(r.date).startsWith(today) && ['drafted', 'applied'].includes(r.status)).length;
const factBank = String($('Fetch fact bank').first().json.data || '');
if (!factBank.includes('F01')) throw new Error('Fact bank could not be read (no fact F01 found)');
if (!models.fast || !models.writer) throw new Error('Models tab needs rows for roles "fast" and "writer"');

return [{ json: { ctx: { settings, models, profile, sources, known_ids: knownIds, companies, fact_bank: factBank, today, applied_today: appliedToday } } }];
