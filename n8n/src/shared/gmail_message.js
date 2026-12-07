// WHY: Reading a fetched Gmail message (full format): decoded text body and headers. Included at build time.
// UPSTREAM: none (pure functions over a Gmail API `payload`).
// DOWNSTREAM: inbox_triage/prefilter_application_emails.js.
// @include shared/html_to_text.js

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

// Why: plain-text body (or stripped HTML when a mail has no text part), whitespace collapsed, capped at maxChars.
function bodyText(payload, maxChars) {
  const part = findPart(payload, 'text/plain') || findPart(payload, 'text/html');
  const raw = part ? decodePart(part.body.data) : '';
  const text = part && part.mimeType === 'text/html' ? htmlToText(raw) : raw;
  return text.replace(/\s+/g, ' ').trim().slice(0, maxChars);
}

// Why: one header value by name (lowercase), or ''.
function header(payload, name) {
  const h = ((payload || {}).headers || []).find(x => String(x.name).toLowerCase() === name);
  return h ? h.value : '';
}
