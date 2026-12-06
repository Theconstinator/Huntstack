// WHY: Decides, for every classified email, which tracker row it belongs to and what changes: status updates,
//      rejection counts, the Agency report queue, unmatched mails, interview notices. Output is one item per write, each
//      tagged `_target` so a Switch sends it to its own write node. In preview mode the only output is one
//      `Triage preview` row per email describing what WOULD happen; nothing else is planned.
//      Routing: rejections, invites and info requests always go to the queue; acknowledgements go there as `application`
//      (deduplicated loosely by first company word, role and 3-day window); `other` is ignored; Unmatched holds only job mails without a company and failed classifications.
//      Re-running the same mails is safe: queued mails and rows already in the target status are left alone.
// UPSTREAM: "LLM Router (classify)" (msg + llm per email, in any order), "Read Applications", "Read Companies", "Read Agency report queue",
//           "Settings object", prefilter_application_emails.js (meta: newest_ms, fetch_errors).
// DOWNSTREAM: "Route triage actions" Switch -> one write node per _target.
// @include shared/job_identity.js
// @include shared/gmail_raw_message.js
// @include shared/optional_node.js
// @include shared/application_status.js
const ACTIVE = ['drafted', 'applied', 'acknowledged', 'info_requested'];
// Why: sender domains that name a mail service or job platform, not the employer, never identify a company.
const GENERIC_DOMAIN_WORDS = new Set(['gmail', 'googlemail', 'outlook', 'hotmail', 'yahoo', 'gmx', 'icloud', 'live', 'proton',
  'protonmail', 'mail', 'jobs', 'karriere', 'career', 'careers', 'recruiting', 'recruitee', 'personio', 'greenhouse', 'lever',
  'workable', 'smartrecruiters', 'successfactors', 'workday', 'myworkday', 'teamtailor', 'bamboohr', 'softgarden', 'onlyfy',
  'prescreen', 'noreply', 'group']);

const settings = $('Settings object').first().json.settings;
const preview = settings.triage_preview;
if (!preview && !settings.notify_email) throw new Error('Settings row notify_email is empty');
const nowIso = $now.toISO();
const items = $input.all().map(i => i.json);
const meta = (items[0] || {}).meta || {};
const emails = items.filter(j => j.msg).sort((a, b) => a.msg.internal_ms - b.msg.internal_ms);

const rows = new Map(allJson('Read Applications').filter(r => r.id).map(r => [String(r.id), { ...r }]));
const companyRows = new Map(allJson('Read Companies').map(r => [normCompany(r.company), { ...r }]));
const touchedCompanies = new Set();
const statusUpdates = new Map();
// Why: what the queue already holds: other kinds by mail link, so nothing is reported twice.
const queued = new Set(allJson('Read Agency report queue').filter(r => r.kind !== 'application').map(r => r.gmail_link));
// Why: application candidates already queued or planned (company, role, day), for the loose duplicate check below.
const DAY_MS = 86400000, FILLER_WORDS = new Set(['the', 'die', 'der', 'das', 'ein', 'eine']);
const dayOf = v => { const t = Date.parse(String(v || '').slice(0, 10)); return Number.isNaN(t) ? null : t; };
const queuedApps = allJson('Read Agency report queue').filter(r => r.kind === 'application')
  .map(r => ({ word: firstCompanyWord(r.company), role: normTitle(r.title), day: dayOf(r.date) }));
const queueRows = [], unmatchedRows = [], noticeEmails = [], previewRows = [];

// Why: the mail's own date (YYYY-MM-DD in the run's time zone), never the run date, so old mail is dated correctly.
const mailDate = msg => new Date(msg.internal_ms).toLocaleDateString('sv-SE', { timeZone: $now.zoneName });
// Why: opens the mail in Gmail from the sheet.
const gmailLink = id => `https://mail.google.com/mail/u/0/#all/${id}`;
// Why: one Unmatched emails row for a mail that could not be matched or classified.
const unmatched = (msg, type, cls) => unmatchedRows.push({ date: mailDate(msg), from: msg.from, subject: msg.subject, type,
  company: (cls && cls.company) || '', role: (cls && cls.role) || '', gmail_link: gmailLink(msg.gmail_id) });
// Why: compact lowercase letters and digits, so "acme-group" and "Acme Group" compare equal.
const compact = s => String(s || '').toLowerCase().replace(/[^a-z0-9äöüß]/g, '');
// Why: "Acme" finds "Acme Austria" (word-boundary prefix) but not "Acmeville".
const sameCompany = (a, b) => !!a && !!b && (a === b || a.startsWith(b + ' ') || b.startsWith(a + ' '));
// Why: the employer name hidden in a sender domain, e.g. jobs.acme-group.com gives "acmegroup".
const domainWords = email => {
  const domain = String(email).split('@')[1];
  return domain ? domain.split('.').slice(0, -1).map(compact).filter(w => w.length >= 4 && !GENERIC_DOMAIN_WORDS.has(w)) : [];
};
// Why: true when a sender domain word contains the company name or the other way round.
const domainMatches = (company, words) => { const c = compact(normCompany(company)); return c.length >= 4 && words.some(w => w.includes(c) || c.includes(w)); };

// Why: finds the application a mail is about: company name from the model first, then the sender domain;
//      open applications before closed ones, then the matching job title, then the most recent.
function findApplication(msg, cls) {
  const key = normCompany(cls.company);
  const words = domainWords(msg.from_email);
  const candidates = [...rows.values()].filter(r => r.status && !NOT_APPLIED_STATUSES.includes(r.status));
  let hits = key ? candidates.filter(r => sameCompany(normCompany(r.company), key)) : [];
  if (!hits.length) hits = candidates.filter(r => domainMatches(r.company, words));
  if (!hits.length) return null;
  const open = hits.filter(r => ACTIVE.includes(r.status));
  let pool = open.length ? open : hits;
  const role = normTitle(cls.role);
  if (role) {
    const sameTitle = pool.filter(r => { const t = normTitle(r.title); return t && sameRole(t, role); });
    if (sameTitle.length) pool = sameTitle;
  }
  return pool.sort((a, b) => String(b.updated_at || b.date).localeCompare(String(a.updated_at || a.date)))[0];
}

// Why: records a status change in memory (later mails of the same run see it) and as one pending write per row.
function setStatus(row, status, reason) {
  row.status = status;
  statusUpdates.set(row.id, { ...(statusUpdates.get(row.id) || { id: row.id }), status, updated_at: nowIso, ...(reason ? { reason } : {}) });
}

// Why: counts one more rejection for the row's company; the new total is written once per company at the end.
function countRejection(row) {
  const key = normCompany(row.company);
  const c = companyRows.get(key) || { company: row.company, attempts: '', rejections: 0, last_applied: '' };
  c.rejections = Number(c.rejections || 0) + 1;
  companyRows.set(key, c);
  touchedCompanies.add(key);
}

// Why: the interview notice is the only email this workflow sends; it needs the mail's essentials at a glance.
function interviewNotice(msg, company, title) {
  const text = [`Interview invite from ${company}`, `Role: ${title}`, `From: ${msg.from}`, `Subject: ${msg.subject}`,
    '', msg.snippet, '', gmailLink(msg.gmail_id)].join('\n');
  return { raw: buildRawMessage({ to: settings.notify_email, subject: `Interview invite: ${company}`, text }) };
}

// Why: "Acme.com", "Acme Group" and "The Acme Technology GmbH" all start with the same significant word "acme";
//      filler words and legal suffixes are skipped.
function firstCompanyWord(company) {
  const words = normCompany(company).split(' ');
  return words.find(w => w && !FILLER_WORDS.has(w)) || '';
}

// Why: job-board mail and employer confirmation word the same application differently; blank or contained roles still match.
function sameRole(a, b) { return !a || !b || a.includes(b) || b.includes(a); }

// Why: true when an application candidate matches one already queued: same first company word, within 3 days, compatible role.
function isDuplicateApplication(word, role, day) {
  return !!word && queuedApps.some(q => q.word === word && sameRole(q.role, role)
    && (q.day === null || day === null || Math.abs(q.day - day) <= 3 * DAY_MS));
}

// Why: appends one Agency report queue row unless it is already queued; returns whether it was new.
//      Applications dedupe loosely (isDuplicateApplication), every other kind by mail, so a re-run adds nothing.
function queue(msg, kind, company, title, row) {
  if (kind === 'application') {
    const word = firstCompanyWord(company), role = normTitle(title), day = dayOf(mailDate(msg));
    if (isDuplicateApplication(word, role, day)) return false;
    queuedApps.push({ word, role, day });
  } else {
    const key = gmailLink(msg.gmail_id);
    if (queued.has(key)) return false;
    queued.add(key);
  }
  queueRows.push({ date: mailDate(msg), company, title, kind, gmail_link: gmailLink(msg.gmail_id), tracker_id: row ? row.id : '' });
  return true;
}

// Why: applies one classified mail to the state and returns the list of planned actions as plain words.
function handle(msg, cls) {
  const plan = [];
  if (cls.type === 'other') return { row: null, plan: ['ignore (other)'] };
  const row = findApplication(msg, cls);
  const company = (row && row.company) || cls.company;
  const title = (row && row.title) || cls.role || '';
  if (!company) { unmatched(msg, cls.type, cls); return { row, plan: ['append to Unmatched emails (no company)'] }; }
  const kind = { rejection: 'rejection', interview_invite: 'interview_invite', request_for_info: 'info_request', acknowledgement: 'application' }[cls.type];
  const isNew = queue(msg, kind, company, title, row);
  plan.push(isNew ? `append to Agency report queue (${kind})` : 'already in Agency report queue');
  if (cls.type === 'interview_invite' && isNew) {
    if (!preview) noticeEmails.push(interviewNotice(msg, company, title));
    plan.push('email interview notice');
  }
  if (!row) return { row, plan };
  if (cls.type === 'rejection' && row.status !== 'rejected') {
    setStatus(row, 'rejected', `rejection email ${mailDate(msg)}`);
    countRejection(row);
    plan.push('set status rejected', 'Companies rejections +1');
  } else if (cls.type === 'interview_invite' && row.status !== 'interview') {
    setStatus(row, 'interview');
    plan.push('set status interview');
  } else if (cls.type === 'acknowledgement' && ['drafted', 'applied'].includes(row.status)) {
    setStatus(row, 'acknowledged');
    plan.push('set status acknowledged');
  } else if (cls.type === 'request_for_info' && ACTIVE.includes(row.status) && row.status !== 'info_requested') {
    setStatus(row, 'info_requested');
    plan.push('set status info_requested');
  }
  return { row, plan };
}

for (const { msg, llm } of emails) {
  const cls = llm && llm.ok ? llm.data : null;
  let row = null, plan;
  if (!cls) {
    unmatched(msg, 'classification_failed');
    plan = ['append to Unmatched emails (classification failed: ' + (llm ? llm.error : 'no result') + ')'];
  } else ({ row, plan } = handle(msg, cls));
  previewRows.push({ date: mailDate(msg), from: msg.from, subject: msg.subject, type: cls ? cls.type : 'classification_failed',
    company: cls ? cls.company : '', role: cls ? cls.role : '', matched_application_id: row ? row.id : '', planned_action: plan.join('; ') });
}

if (preview) {
  // Why: a preview row that is not an email but a warning, so a preview never looks complete when a limit cut it short.
  const notice = (subject, action) => previewRows.push({ date: '', from: '(run notice)', subject, type: '', company: '', role: '', matched_application_id: '', planned_action: action });
  if (meta.list_cut) notice('Gmail listing hit the page limit; the oldest mails of the window were not listed', 'narrow triage_keywords or lookback');
  if (meta.fetch_capped) notice('More mails matched than one run fetches; only the oldest were handled', 'a live run continues from the checkpoint');
  return previewRows.map(r => ({ json: { _target: 'preview', ...r } }));
}
const tag = (target, list) => list.map(r => ({ json: { _target: target, ...r } }));
const out = [
  ...tag('applications', [...statusUpdates.values()]),
  ...tag('companies', [...touchedCompanies].map(k => { const c = companyRows.get(k); return { company: c.company, attempts: c.attempts, rejections: c.rejections, last_applied: c.last_applied }; })),
  ...tag('agency_report', queueRows),
  ...tag('unmatched', unmatchedRows),
  ...tag('email', noticeEmails),
];
// The checkpoint is written last, and only when every fetch worked, so a failed fetch is retried next run.
if (meta.newest_ms && !meta.fetch_errors) out.push({ json: { _target: 'checkpoint', key: 'last_gmail_check', value: new Date(meta.newest_ms).toISOString() } });
return out;
