// WHY: Matches the result to its Applications row and decides what to write. Only a row still `claimed`
//      accepts a result (an unknown id gives 404, any other status 409), so a repeated or stale result cannot overwrite what the Inbox
//      triage or the owner has set since. needs_human, failed, needs_captcha and filled_dry_run also go to Apply manually
//      (submitted_unconfirmed does not: the application probably went out).
// UPSTREAM: "Check result request", "Read Applications (result)" (the row, by id), "Read Settings (result)" (this node's input: for applications_folder).
// DOWNSTREAM: "Result plan ok?" IF.
// @include shared/settings_rows.js
const ACCEPTING = ['claimed'];
const req = $('Check result request').first().json;
const row = $('Read Applications (result)').all().map(i => i.json).find(r => String(r.id) === req.id);
if (!row) return { json: { ok: false, code: 404, error: 'unknown id' } };
if (!ACCEPTING.includes(row.status)) return { json: { ok: false, code: 409, error: `row status is "${row.status}", not claimed` } };
return { json: {
  ok: true, status: req.status, has_screenshot: !!req.screenshot_b64,
  manual: ['needs_human', 'failed', 'needs_captcha', 'filled_dry_run'].includes(req.status),
  folder_id: settingsFromRows($input.all()).applications_folder || '',
  row: { id: row.id, date: row.date, company: row.company, title: row.title, url: row.url, fit: row.fit,
    cv_link: row.cv_link, cv_doc_id: row.cv_doc_id, cover_letter: row.cover_letter },
} };
