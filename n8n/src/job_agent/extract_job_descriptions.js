// WHY: Gets the full posting text (karriere.at embeds it as a JobPosting JSON block) and turns each job into
//      a scoring request for the `fast` model. Emails found in the text are kept so the score step cannot
//      invent an application address. Also keeps variants rejected at this company out of the best_cv choices.
//      Detects the application channel and apply URL from the raw HTML (shared/apply_channels.js) and carries them on the job.
//      An expired posting is flagged `expired` and sent on as a noop item, so no scoring call is spent on it.
// UPSTREAM: "Fetch job pages" HTTP node (one item per job, paired with normalize_and_filter_jobs.js).
// DOWNSTREAM: "LLM Router (score)" (noop items pass through without a call), then select_jobs_to_apply.js.
// @include shared/html_to_text.js
// @include shared/job_identity.js
// @include shared/apply_channels.js

// Why: the JobPosting description is cleaner than the whole page; fall back to page text. validThrough
//      (expiry date) is returned with it so expired postings can be dropped.
function postingText(html) {
  for (const m of String(html || '').matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)) {
    try {
      const d = JSON.parse(m[1]);
      for (const x of [].concat(d['@graph'] || d)) if (x['@type'] === 'JobPosting' && x.description) return { text: htmlToText(x.description), validThrough: String(x.validThrough || '') };
    } catch (e) { /* not JSON, try next block */ }
  }
  return { text: htmlToText(html), validThrough: '' };
}

// Why: a posting is expired when its JobPosting validThrough or a stated application deadline (DD.MM.YYYY after
//      "Bewerbungsfrist", "deadline" ...) is before today. Other date formats in the text are not parsed.
const DEADLINE = /(?:bewerbungsfrist|bewerbungsschluss|bewerbung(?:en)? bis|bewerben sie sich bis|application deadline|deadline|apply by)\D{0,30}?(\d{1,2})\.(\d{1,2})\.(\d{4})/i;
function isExpired(job, today) {
  const vt = String(job.valid_through || '').slice(0, 10);
  if (/^\d{4}-\d{2}-\d{2}$/.test(vt) && vt < today) return true;
  const m = String(job.description || '').match(DEADLINE);
  return !!m && `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}` < today;
}

const ctx = $('Load run context').first().json.ctx;
// Why: CV variant names describe the owner's career, so they live in the private Profile tab, not in code.
const cvVariants = String(ctx.profile.cv_variants || '').split(',').map(s => s.trim()).filter(Boolean);
if (!cvVariants.length) throw new Error('Profile row cv_variants is empty (comma separated CV names)');
const job = { ...$('Normalize and filter jobs').item.json.job };
// Why: after a rejection the same CV variant is not offered again for that company (unless no other exists).
const rejectedCvs = ctx.rejected_cvs[normCompany(job.company)] || [];
const offeredCvs = cvVariants.filter(v => !rejectedCvs.includes(v));
if (!offeredCvs.length) offeredCvs.push(...cvVariants);
const failed = $json.error || !$json.data;
const posting = failed ? { text: job.snippet || '', validThrough: '' } : postingText($json.data);
job.description = posting.text.slice(0, 8000);
job.valid_through = posting.validThrough;
job.page_fetch_failed = !!failed;
// Why: channel decides later whether the job is queued for the browser worker or listed under Apply manually; a failed page fetch still uses the URL.
const found = detectApplyChannel(failed ? '' : $json.data, job.url);
job.channel = found.channel;
job.apply_url = found.apply_url;
job.automatable = AUTOMATABLE_CHANNELS.includes(found.channel);
job.emails_in_posting = [...new Set((job.description.match(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g) || []).map(e => e.toLowerCase()))];
if (isExpired(job, ctx.today)) { job.expired = true; return { json: { job, noop: true } }; }
return {
  json: {
    job,
    model_cfg: ctx.models.fast,
    system: __PROMPT_SCORE__.replace('{{CV_VARIANTS}}', offeredCvs.join(', ')) + '\n' + (ctx.profile.scoring_profile || ''),
    user: [`Company: ${job.company}`, `Title: ${job.title}`, `City: ${job.city}`,
      `Emails in posting: ${job.emails_in_posting.join(', ') || 'none'}`, '', 'POSTING:', job.description].join('\n'),
    schema: {
      type: 'object',
      properties: {
        fit: { type: 'integer' }, best_cv: { type: 'string', enum: offeredCvs },
        language: { type: 'string', enum: ['de', 'en'] }, apply_email: { type: 'string' }, reason: { type: 'string' },
        must_haves_missing: { type: 'array', items: { type: 'string' } },
      },
      required: ['fit', 'best_cv', 'language', 'apply_email', 'reason', 'must_haves_missing'], additionalProperties: false,
    },
    max_tokens: 500,
    workflow: 'Job Agent v0', job_id: job.id, step: 'score',
    cost_so_far: 0, cost_cap: ctx.settings.cost_cap_per_app,
  },
};
