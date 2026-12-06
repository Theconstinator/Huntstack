// WHY: Decides which time window of the mailbox to look at and builds the Gmail search for it. Normal runs start
//      at the last checkpoint (Settings last_gmail_check); preview runs look back triage_lookback_days instead
//      and never touch the checkpoint. The search itself already filters by keyword, ignored senders and own mail,
//      so Gmail returns a few hundred ids instead of the whole inbox and the whole window fits in one listing.
// UPSTREAM: "Settings object" (settings.last_gmail_check, triage_preview, triage_lookback_days, triage_keywords,
//           triage_ignore_senders).
// DOWNSTREAM: "List Gmail messages" (uses q), prefilter_application_emails.js (uses after_ms).
// @include shared/triage_terms.js
const s = $('Settings object').first().json.settings;
let afterMs;
if (s.triage_preview) {
  afterMs = Date.now() - (Number(s.triage_lookback_days) || 14) * 86400000;
} else {
  afterMs = Date.parse(s.last_gmail_check);
  if (!Number.isFinite(afterMs)) throw new Error('Settings row last_gmail_check is missing or not an ISO time');
}
const t = triageTerms(s);
// Why: quotes a search term so multi-word phrases and umlauts stay one term.
const quote = x => `"${x.replace(/"/g, '')}"`;
// Gmail matches words loosely (stemming), so this is a superset of what the prefilter keeps afterwards.
const match = [`subject:(${t.keywords.map(quote).join(' OR ')})`, `from:(${t.keywords.map(quote).join(' OR ')})`, ...t.strong.map(quote)].join(' OR ');
const q = `after:${Math.floor(afterMs / 1000)} -in:sent -in:drafts -from:me -from:(${t.ignore.join(' OR ')}) (${match})`;
return [{ json: { q, after_ms: afterMs } }];
