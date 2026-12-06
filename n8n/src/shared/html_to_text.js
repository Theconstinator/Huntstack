// WHY: Job pages arrive as HTML; models and filters need plain text. Included at build time.
// UPSTREAM: none (pure function). DOWNSTREAM: job_agent/parse_job_listings.js, job_agent/extract_job_descriptions.js,
//           inbox_triage/prefilter_application_emails.js.

// Why: strips scripts, styles and tags, decodes common entities, collapses whitespace.
function htmlToText(html) {
  return String(html || '')
    .replace(/<(script|style|svg|noscript|head)[^>]*>[\s\S]*?<\/\1>/gi, ' ')
    .replace(/<br\s*\/?>|<\/(p|li|div|h[1-6])>/gi, '\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'")
    .replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
    .replace(/[ \t\r\f\v]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
}
