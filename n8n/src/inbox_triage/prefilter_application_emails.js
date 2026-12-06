// WHY: Decodes the fetched Gmail messages and keeps only those that look job-application related, so the model
//      classifies a handful of mails instead of the whole inbox. A keyword counts in the subject or sender name; the
//      body counts only for a strong phrase. Ignored senders are dropped (the Gmail search already excludes the
//      owner's own mail). Also finds the
//      newest message time, which becomes the next checkpoint.
// UPSTREAM: "Fetch Gmail messages" (full-format message per item; failed fetches arrive as items with `error`),
//           "Plan Gmail search" (after_ms), "Build message fetch list" (limits), "Settings object" (optional
//           triage_keywords, triage_ignore_senders).
// DOWNSTREAM: build_classification_calls.js; plan_triage_actions.js reads `meta` from item 0.
// @include shared/html_to_text.js
// @include shared/triage_terms.js
const MAX_BODY_CHARS = 3000;

// Why: Gmail encodes body parts as base64url.
function decodePart(data) {
  return Buffer.from(String(data || '').replace(/-/g, '+').replace(/_/g, '/'), 'base64').toString('utf8');
}

// Why: finds the first part of the MIME tree with the given type that carries data.
function findPart(part, mime) {
  if (!part) return null;
  if (part.mimeType === mime && part.body && part.body.data) return part;
  for (const p of part.parts || []) { const hit = findPart(p, mime); if (hit) return hit; }
  return null;
}

// Why: plain-text body (or stripped HTML when a mail has no text part), capped for the model and the keyword check.
function bodyText(payload) {
  const part = findPart(payload, 'text/plain') || findPart(payload, 'text/html');
  const raw = part ? decodePart(part.body.data) : '';
  const text = part && part.mimeType === 'text/html' ? htmlToText(raw) : raw;
  return text.replace(/\s+/g, ' ').trim().slice(0, MAX_BODY_CHARS);
}

// Why: one header value by name, or ''.
function header(payload, name) {
  const h = ((payload || {}).headers || []).find(x => String(x.name).toLowerCase() === name);
  return h ? h.value : '';
}

const s = $('Settings object').first().json.settings;
const afterMs = $('Plan Gmail search').first().json.after_ms;
const terms = triageTerms(s);
const limits = $('Build message fetch list').first().json.limits || {};
// Why: true when the sender address matches an ignored domain (or subdomain) or address.
const ignored = email => terms.ignore.some(d => email === d || email.endsWith('@' + d) || email.endsWith('.' + d));
const kept = [];
let fetchErrors = 0, newestMs = 0;
for (const it of $input.all()) {
  const m = it.json;
  if (m.error || !m.id) { fetchErrors++; continue; }
  const internalMs = Number(m.internalDate);
  if (internalMs <= afterMs) continue;
  newestMs = Math.max(newestMs, internalMs);
  const from = header(m.payload, 'from');
  const fromEmail = (from.match(/<([^>]+)>/) || [null, from])[1].trim().toLowerCase();
  if (ignored(fromEmail)) continue;
  const subject = header(m.payload, 'subject');
  const head = `${subject} ${from.replace(/<[^>]*>/, '')}`.toLowerCase();
  const body = bodyText(m.payload);
  const text = `${subject} ${m.snippet || ''} ${body}`.toLowerCase();
  if (!terms.keywords.some(k => head.includes(k)) && !terms.strong.some(p => text.includes(p))) continue;
  kept.push({ gmail_id: m.id, internal_ms: internalMs, from, from_email: fromEmail, subject, snippet: m.snippet || '', body });
}
const meta = { fetch_errors: fetchErrors, newest_ms: newestMs || null, list_cut: !!limits.list_cut, fetch_capped: !!limits.fetch_capped };
if (!kept.length) return [{ json: { noop: true, meta } }];
return kept.map((msg, i) => ({ json: i === 0 ? { msg, meta } : { msg } }));
