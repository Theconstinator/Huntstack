// WHY: Builds the end-of-day picture from the tracker tabs: adds good jobs that fell through to "Apply manually",
//      then composes one email (applied today, manual list, browser worker results and stuck claims, rejections, interviews, cost,
//      top parked reasons).
// UPSTREAM: "Settings object", "Read Applications", "Read Apply manually", "Read Log", "Read Agency report queue", "Fetch sheet tab ids"
//           (Sheets metadata, used only to link to the right tab; may have failed).
// DOWNSTREAM: "Route summary actions" Switch: `manual` items to "Append to Apply manually", `email` to "Send evening summary".
// @include shared/gmail_raw_message.js
// @include shared/optional_node.js
// @include shared/application_status.js
const s = $('Settings object').first().json.settings;
const today = $now.toISODate();
const apps = allJson('Read Applications');
const manual = allJson('Read Apply manually');
const log = allJson('Read Log');
const isToday = v => String(v || '').startsWith(today);
const manualIds = new Set(manual.map(r => String(r.id)));

// Why: parked jobs that scored well must be on the manual list even if the job run did not put them there.
const missing = new Map();
for (const r of apps) {
  if (isToday(r.updated_at) && Number(r.fit) >= s.fit_floor && NOT_APPLIED_STATUSES.includes(r.status) && !manualIds.has(String(r.id))) missing.set(String(r.id), r);
}
const manualRows = [...missing.values()].map(r => ({ _target: 'manual', id: r.id, date: r.date, company: r.company, title: r.title, url: r.url,
  fit: r.fit, reason: r.reason, cv_link: r.cv_link || '', cover_letter: r.cover_letter || '', updated_at: $now.toISO() }));

const tab = (firstJson('Fetch sheet tab ids').sheets || []).map(x => x.properties || {}).find(p => p.title === 'Apply manually');
const manualLink = `https://docs.google.com/spreadsheets/d/__SHEET_ID__/edit` + (tab ? `#gid=${tab.sheetId}` : '');
// Why: one bullet line per job.
const line = r => `- ${r.company}: ${r.title} (fit ${r.fit || '-'}, ${r.status})`;
const applied = apps.filter(r => isToday(r.date) && !NOT_APPLIED_STATUSES.includes(r.status));
const rejected = apps.filter(r => r.status === 'rejected' && isToday(r.updated_at));
const interviews = apps.filter(r => r.status === 'interview' && isToday(r.updated_at));
// Why: portal rows (they have an apply_url) whose worker result came in today, counted by status; a row left `claimed` means the worker never reported back.
const workerToday = apps.filter(r => r.apply_url && WORKER_RESULT_STATUSES.includes(r.status) && isToday(r.updated_at));
const workerCounts = WORKER_RESULT_STATUSES.map(st => [st, workerToday.filter(r => r.status === st).length]).filter(([, n]) => n);
const stuck = apps.filter(r => r.status === 'claimed');
const needReply = apps.filter(r => r.status === 'info_requested' && isToday(r.updated_at));
// Why: the queue is the complete record of mail activity (also applications made outside the agent), counted by kind.
const queueToday = allJson('Read Agency report queue').filter(r => isToday(r.date));
const queueCount = kind => queueToday.filter(r => r.kind === kind).length;
const costToday = log.filter(r => isToday(r.time)).reduce((a, r) => a + Number(r.cost_usd || 0), 0);
const parkedToday = apps.filter(r => r.status === 'parked' && isToday(r.updated_at));
const reasons = {};
for (const r of parkedToday) {
  const k = String(r.reason || 'no reason').replace(/\d+(\.\d+)?/g, '#').slice(0, 120);
  reasons[k] = (reasons[k] || 0) + 1;
}
const topReasons = Object.entries(reasons).sort((a, b) => b[1] - a[1]).slice(0, 5);
const text = [
  `Evening summary ${today}`, '',
  `Applied or drafted today: ${applied.length}`, ...applied.map(line), '',
  `Apply manually list: ${manual.length + manualRows.length} jobs (${manualRows.length} added by this summary)`, manualLink, '',
  `Browser worker results today: ${workerCounts.length ? workerCounts.map(([st, n]) => `${st} ${n}`).join(', ') : 'none'}`,
  `stuck in browser worker: ${stuck.length}`, ...stuck.map(r => `- ${r.company}: ${r.title}`), '',
  `Rejections today: ${rejected.length}`, ...rejected.map(line), '',
  `Interviews today: ${interviews.length}`, ...interviews.map(line), '',
  `Employer asked for information today: ${needReply.length}`, ...needReply.map(line), '',
  `Agency report queue today: ${queueCount('application')} applications sent, ${queueCount('rejection')} rejections, ${queueCount('interview_invite')} invites, ${queueCount('info_request')} info requests`, '',
  `Model cost today: $${costToday.toFixed(4)}`, '',
  `Parked today: ${parkedToday.length} (top reasons):`, ...(topReasons.length ? topReasons.map(([r, n]) => `- ${n}x ${r}`) : ['- none']),
].join('\n');
return [...manualRows.map(r => ({ json: r })),
  { json: { _target: 'email', raw: buildRawMessage({ to: s.notify_email, subject: `Huntstack evening summary ${today}`, text }) } }];
