// WHY: Gets the full posting text (karriere.at embeds it as a JobPosting JSON block) and turns each job into
//      a scoring request for the `fast` model. Emails found in the text are kept so the score step cannot
//      invent an application address. Also keeps variants rejected at this company out of the best_cv choices.
// UPSTREAM: "Fetch job pages" HTTP node (one item per job, paired with normalize_and_filter_jobs.js).
// DOWNSTREAM: "LLM Router (score)".
// @include shared/html_to_text.js
// @include shared/job_identity.js

// Why: the JobPosting description is cleaner than the whole page; fall back to page text.
function postingText(html) {
  for (const m of String(html || '').matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)) {
    try {
      const d = JSON.parse(m[1]);
      for (const x of [].concat(d['@graph'] || d)) if (x['@type'] === 'JobPosting' && x.description) return htmlToText(x.description);
    } catch (e) { /* not JSON, try next block */ }
  }
  return htmlToText(html);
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
job.description = failed ? (job.snippet || '') : postingText($json.data).slice(0, 8000);
job.page_fetch_failed = !!failed;
job.emails_in_posting = [...new Set((job.description.match(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g) || []).map(e => e.toLowerCase()))];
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
