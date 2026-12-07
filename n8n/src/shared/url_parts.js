// WHY: The n8n Cloud Code sandbox has no `URL` or `URLSearchParams` global, so every place that needs a host, an origin or an absolute
//      link uses these string helpers instead. Included at build time by `// @include shared/url_parts.js`.
// UPSTREAM: none (pure functions over URL strings).
// DOWNSTREAM: job_agent/parse_job_listings.js (page origin, absolute job links), shared/apply_channels.js (apply-URL host matching).

// Why: scheme://[user@]host[:port] split once; every helper reads this so none re-implements the pattern.
const URL_START = /^([a-z][a-z0-9+.-]*):\/\/(?:[^@\/?#]*@)?(\[[^\]]+\]|[^\/?#:]*)(:\d+)?/i;

// Why: scheme://host[:port] of an absolute URL, or '' if the input is not one.
function urlOrigin(url) {
  const m = String(url).trim().match(URL_START);
  return m && m[2] ? m[1].toLowerCase() + '://' + m[2].toLowerCase() + (m[3] || '') : '';
}

// Why: lowercase hostname without port, or '' if the input is not an absolute URL.
function urlHost(url) {
  const m = String(url).trim().match(URL_START);
  return m ? m[2].toLowerCase() : '';
}

// Why: turns a link found in a page (absolute, protocol-relative, root-relative or path-relative) into an absolute URL; '' if impossible.
function absoluteUrl(href, base) {
  const h = String(href).trim();
  if (URL_START.test(h)) return h;
  const origin = urlOrigin(base);
  if (h.startsWith('//')) return origin ? origin.split(':')[0] + ':' + h : 'https:' + h;
  if (!origin) return '';
  if (h.startsWith('/')) return origin + h;
  const dir = String(base).trim().slice(origin.length).split(/[?#]/)[0].replace(/[^\/]*$/, '') || '/';
  return origin + dir + h;
}
