// WHY: The one place that decides HOW a posting is applied for (karriere.at form, Personio, rexx, ... or email/LinkedIn/unknown) and
//      which channels the local browser worker may automate. Change a host pattern or the automatable list here only.
// UPSTREAM: shared/url_parts.js (urlHost); input is the raw posting HTML and the posting URL.
// DOWNSTREAM: job_agent/extract_job_descriptions.js (sets job.channel, job.apply_url, job.automatable); the browser worker gateway
//             reads the resulting `platform` column, not this file.
// @include shared/url_parts.js

// Why: channels the browser worker can fill. LinkedIn and StepStone are never automated (their terms ban bots);
//      workday, erecruiter and successfactors need a separate account per employer, so they stay manual.
const AUTOMATABLE_CHANNELS = ['karriere_at', 'personio', 'rexx', 'softgarden', 'greenhouse', 'lever', 'join', 'onlyfy', 'company_form'];

// Why: apply-URL host -> channel. First match wins. Only bewerben.karriere.at is karriere.at's own form;
//      other karriere.at hosts are the job board itself (see AGGREGATOR_HOST).
const CHANNEL_HOSTS = [
  ['karriere_at', /^bewerben\.karriere\.at$/],
  ['personio', /(?:^|\.)jobs\.personio\.(?:de|com)$/],
  ['rexx', /(?:^|\.)rexx-(?:systems|recruiting)\.com$/],
  ['softgarden', /(?:^|\.)softgarden\.(?:io|de)$/],
  ['erecruiter', /(?:^|\.)bewerberportal\.at$|(?:^|\.)erecruiter\.(?:at|net|eu)$/],
  ['successfactors', /(?:^|\.)(?:successfactors|sapsf)\.(?:com|eu)$/],
  ['workday', /(?:^|\.)(?:myworkdayjobs|myworkdaysite|myworkday)\.com$/],
  ['greenhouse', /(?:^|\.)greenhouse\.io$/],
  ['lever', /(?:^|\.)lever\.co$/],
  ['join', /(?:^|\.)join\.com$/],
  ['onlyfy', /(?:^|\.)onlyfy\.(?:jobs|com)$/],
  ['linkedin', /(?:^|\.)linkedin\.com$/],
  ['stepstone', /(?:^|\.)stepstone\.(?:at|de|com)$/],
];
// Why: a page full of share links must not make a job look like a LinkedIn job; these are only trusted as the apply URL itself.
const SOCIAL_CHANNELS = ['linkedin', 'stepstone'];
// Why: job boards and recruiting-agency redirectors are not "the company's own form".
const AGGREGATOR_HOST = /(?:^|\.)(?:karriere\.at|stepstone\.\w+|linkedin\.com|indeed\.\w+|xing\.com|glassdoor\.\w+|monster\.\w+|willhaben\.at|aplitrak\.com|broadbean\.com)$/;
// Why: karriere.at embeds these in its page JSON (plain or escaped inside a string): the apply link and the "apply with profile" flag.
const APPLY_URL_JSON = /\\?"applyUrl\\?"\s*:\s*\\?"([^"\\]+)/;
const SMART_APPLY_JSON = /\\?"isSmartApplyJob\\?"\s*:\s*true/;

// Why: channel for one URL, or '' when its host is on no list.
function channelForUrl(url) {
  const host = urlHost(url);
  const hit = CHANNEL_HOSTS.find(([, re]) => re.test(host));
  return hit ? hit[0] : '';
}

// Why: page JSON escapes slashes and ampersands; undo that so URLs can be parsed.
function unescapeUrls(html) {
  return String(html || '').replace(/\\u002f/gi, '/').replace(/\\\//g, '/').replace(/\\u0026|&amp;/gi, '&');
}

// Why: returns { channel, apply_url } from the raw posting HTML and the posting URL. Order: karriere.at "apply with profile" flag
//      (only when its apply URL has no host or a karriere.at host), the structured apply URL, the posting URL itself, any ATS link in the page, a mailto link, the apply URL on an unknown
//      host (company form), the posting on a non-board host (company page), else unknown.
function detectApplyChannel(html, jobUrl) {
  const text = unescapeUrls(html);
  const applyUrl = (text.match(APPLY_URL_JSON) || [])[1] || '';
  if (SMART_APPLY_JSON.test(text)) {
    const host = urlHost(applyUrl);
    if (!host || /(?:^|\.)karriere\.at$/.test(host)) return { channel: 'karriere_at', apply_url: applyUrl || jobUrl };
  }
  const fromApply = channelForUrl(applyUrl);
  if (fromApply) return { channel: fromApply, apply_url: applyUrl };
  const fromJob = channelForUrl(jobUrl);
  if (fromJob) return { channel: fromJob, apply_url: jobUrl };
  for (const u of text.match(/https?:\/\/[^\s"'<>\\)]+/g) || []) {
    const c = channelForUrl(u);
    if (c && !SOCIAL_CHANNELS.includes(c)) return { channel: c, apply_url: u };
  }
  if (applyUrl && urlHost(applyUrl) && !AGGREGATOR_HOST.test(urlHost(applyUrl))) return { channel: 'company_form', apply_url: applyUrl };
  if (/mailto:/i.test(text)) return { channel: 'email', apply_url: '' };
  const jobHost = urlHost(jobUrl);
  if (jobHost && !AGGREGATOR_HOST.test(jobHost)) return { channel: 'company_form', apply_url: jobUrl };
  return { channel: 'unknown', apply_url: '' };
}
