// WHY: Turns the pages of Gmail search results into one item per message id to fetch. At most MAX_PER_RUN
//      messages are taken per run, the OLDEST ones, because the checkpoint can then move forward without skipping
//      anything: a bigger backlog is simply finished by the next run. If the listing itself hit the page limit of the
//      HTTP node, the OLDEST mails of the window were never listed; a live run stops with an error (moving the
//      checkpoint would skip them for good), a preview run goes on and reports it.
// UPSTREAM: "List Gmail messages" (one item per result page, newest message first; the last page still carries
//           nextPageToken when the page limit cut the listing short), "Settings object".
// DOWNSTREAM: "Any messages?" IF node, then "Fetch Gmail messages"; prefilter_application_emails.js reads `limits` from item 0.
const MAX_PER_RUN = 200;
const pages = $input.all().map(it => it.json);
const listCut = pages.length > 0 && !!pages[pages.length - 1].nextPageToken;
if (listCut && !$('Settings object').first().json.settings.triage_preview) {
  throw new Error('Gmail listing hit the page limit, so older mail in the window was not listed. Move Settings last_gmail_check forward or narrow triage_keywords, then rerun.');
}
const ids = [];
for (const p of pages) for (const m of (p.messages || [])) if (!ids.includes(m.id)) ids.push(m.id);
if (!ids.length) return [{ json: { noop: true } }];
const batch = ids.slice(-MAX_PER_RUN);
const limits = { list_cut: listCut, fetch_capped: ids.length > batch.length, listed: ids.length };
return batch.map((id, i) => ({ json: i === 0 ? { id, limits } : { id } }));
