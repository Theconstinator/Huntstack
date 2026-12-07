// WHY: Chooses the oldest Applications row the worker may take (status `queued_portal`) and prepares the claim: the row is written as
//      `claimed` with a worker_lock, so it is never offered twice and is never re-queued automatically (a stuck `claimed` row is listed
//      by the Evening summary). Queued rows that cannot be worked are marked needs_human instead of being offered: no apply_url or
//      cv_doc_id, or the same apply_url as another row that is neither queued nor parked (never apply twice to one posting;
//      a re-apply after a rejection goes to the owner this way too).
//      Returns noop (with a reason) when nothing can be taken, the Applications tab lacks a needed column, or the Profile lacks the contact basics.
// UPSTREAM: "Check claim request" (worker_id), "Claim settings" (dry_run), "Read Profile (claim)", "Read Applications (claim)" (this node's input).
// DOWNSTREAM: "Route pick". Output order matters: item 0 is always the claim (or noop) item, because later nodes read
//             `$('Pick claimable row').first()`. Further items are `flag` (Applications update) and `manual` (Apply manually row) per flagged row.
//             "Lock row" writes id, status, worker_lock and updated_at only; the Sheet node drops `claim` and `_target`.
// @include shared/settings_rows.js
// Profile row key -> candidate field. Values live only in the private Sheet.
const CONTACT_KEYS = {
  contact_first_name: 'first_name', contact_last_name: 'last_name', contact_email: 'email', contact_phone: 'phone',
  contact_city: 'city', contact_postcode: 'postcode', contact_country: 'country', contact_linkedin: 'linkedin',
  contact_salary_expectation: 'salary_expectation', contact_notice_period: 'notice_period', contact_work_permit: 'work_permit',
  contact_german_level: 'german_level', contact_citizenship: 'citizenship', contact_available_from: 'available_from',
};
const REQUIRED_PROFILE = ['contact_first_name', 'contact_last_name', 'contact_email'];
const REQUIRED_COLUMNS = ['worker_lock', 'worker_note', 'apply_url', 'cv_doc_id'];
const nowIso = $now.toISO();

// Why: a posting counts as "already worked on" once a row for it left the queue for anything but parked: claimed, a worker
//      result, failed, or a status inbox triage set later (acknowledged, interview, info_requested, rejected...).
const pastQueue = status => !['queued_portal', 'parked'].includes(status);
// Why: the same posting may be written with a different case or a trailing slash.
const urlKey = u => String(u || '').trim().toLowerCase().replace(/\/+$/, '');

// Why: the Applications update that parks a row for the owner.
const flagRow = (r, note) => ({ _target: 'flag', id: r.id, status: 'needs_human', worker_note: note, worker_lock: '', updated_at: nowIso });
// Why: the same job on the Apply manually tab, with the CV link and letter ready.
const manualRow = (r, note) => ({ _target: 'manual', id: r.id, date: r.date, company: r.company, title: r.title, url: r.url, fit: r.fit,
  reason: `worker needs_human: ${note}`, cv_link: r.cv_link, cover_letter: r.cover_letter, updated_at: nowIso });

// Why: why a queued row cannot be offered to the worker, or '' when it can.
function problem(r, rows) {
  const missing = ['apply_url', 'cv_doc_id'].filter(k => !String(r[k] || '').trim());
  if (missing.length) return `queued row lacks ${missing.join(' and ')}`;
  const dup = rows.some(o => o.id !== r.id && pastQueue(o.status) && urlKey(o.apply_url) === urlKey(r.apply_url));
  return dup ? 'duplicate apply_url' : '';
}

// Why: Applications has no language column; the letter's own words say whether it is German or English.
function guessLanguage(letter) {
  const words = String(letter || '').toLowerCase().match(/[a-zäöüß]+/g) || [];
  const de = new Set(['und', 'der', 'die', 'das', 'ich', 'mit', 'für', 'bei', 'ihr', 'ihre', 'sehr', 'geehrte', 'freundlichen', 'grüßen']);
  const en = new Set(['and', 'the', 'with', 'for', 'my', 'your', 'dear', 'regards', 'sincerely', 'position', 'team']);
  const score = set => words.filter(w => set.has(w)).length;
  return score(de) > score(en) ? 'de' : 'en';
}

const noop = reason => ({ json: { _target: 'claim', noop: true, reason } });
const rows = $input.all().map(i => i.json).filter(r => r.id);
if (!rows.length) return noop('nothing queued');
const lacking = REQUIRED_COLUMNS.filter(c => !(c in rows[0]));
if (lacking.length) return noop(`Applications lacks columns: ${lacking.join(', ')}`);
const profile = settingsFromRows($('Read Profile (claim)').all());
const val = k => String(profile[k] === undefined ? '' : profile[k]).trim();
const missing = REQUIRED_PROFILE.filter(k => !val(k));
if (missing.length) return noop(`Profile rows missing: ${missing.join(', ')}`);

// Oldest first (updated_at, else date); equal ages keep Sheet order. Unworkable rows are flagged until a workable one is found.
const age = r => Date.parse(r.updated_at) || Date.parse(r.date) || Infinity;
const queued = rows.filter(r => r.status === 'queued_portal').sort((a, b) => age(a) - age(b));
const flagItems = [];
let row = null;
for (const r of queued) {
  const why = problem(r, rows);
  if (!why) { row = r; break; }
  flagItems.push({ json: flagRow(r, why) }, { json: manualRow(r, why) });
}
if (!row) return [noop('nothing queued'), ...flagItems];
const candidate = {};
for (const [key, field] of Object.entries(CONTACT_KEYS)) candidate[field] = val(key);
const lock = `${$('Check claim request').first().json.worker_id}|${nowIso}`;
return [{ json: { _target: 'claim', id: row.id, status: 'claimed', worker_lock: lock, updated_at: nowIso,
  claim: { row, candidate, language: guessLanguage(row.cover_letter), dry_run: $('Claim settings').first().json.settings.dry_run } } },
  ...flagItems];
