// WHY: The tailor, critic, revision and final-decision steps must share one definition of the request,
//      the output schemas and the format checks. Included at build time by `// @include shared/tailoring_rules.js`.
// UPSTREAM: prompts/tailor_cv_and_letter_system.md and prompts/critic_check_application_system.md (inlined by
//           workflow_building_blocks.py as __PROMPT_TAILOR__ / __PROMPT_CRITIC__); the Profile tab row `cv_placeholders`.
// DOWNSTREAM: process_job/build_tailor_call.js, build_critic_call.js, build_revision_call.js,
//             build_recheck_call.js, decide_final_version.js.

const LETTER_LIMIT = 1800;

// Why: the letter language name given to the model, from the job's detected language code.
function letterLanguage(job) {
  return job.language === 'de' ? 'German' : 'English';
}

// Why: the CV placeholder list (names, limits, bullet counts) lives in the private Sheet, not in code.
function cvPlaceholders(ctx) {
  try { return JSON.parse(ctx.profile.cv_placeholders || '[]'); } catch (e) { throw new Error('Profile row cv_placeholders is not valid JSON'); }
}

// Why: the job titles the candidate accepts live in the private Profile tab (row allowed_titles).
function allowedTitles(ctx) {
  const t = String(ctx.profile.allowed_titles || '').trim();
  if (!t) throw new Error('Profile row allowed_titles is empty');
  return t;
}

// Why: same system prompt for every job in a run, so the model provider can cache it.
function tailorSystem(ctx) {
  const rules = cvPlaceholders(ctx).map(p => `- ${p.key}: ` + (p.bullets
    ? `exactly ${p.bullets} bullets, ${p.rule}`
    : `at most ${p.max_chars} characters, ${p.rule}`)).join('\n');
  return __PROMPT_TAILOR__.replace('{{PLACEHOLDER_RULES}}', rules).replace('{{LETTER_LIMIT}}', LETTER_LIMIT)
    .replace('{{ALLOWED_TITLES}}', allowedTitles(ctx)) + '\n' + ctx.fact_bank;
}

// Why: the job-specific part of the tailoring request.
function tailorUser(job) {
  return [
    `Target company: ${job.company}`,
    `Job title: ${job.title}`,
    `letter_language: ${letterLanguage(job)}`,
    `best_cv: ${job.best_cv}`,
    '', 'POSTING:', job.description || job.snippet || '',
  ].join('\n');
}

// Why: structured output keeps the answer parseable; limits are checked in localIssues because
//      JSON schema length limits are not supported by every provider.
function tailorSchema(ctx) {
  const props = {};
  for (const p of cvPlaceholders(ctx)) props[p.key] = { type: 'string' };
  props.cover_letter = { type: 'string' };
  props.claims = {
    type: 'array',
    items: {
      type: 'object',
      properties: { text: { type: 'string' }, fact_id: { type: 'string' } },
      required: ['text', 'fact_id'], additionalProperties: false,
    },
  };
  return { type: 'object', properties: props, required: Object.keys(props), additionalProperties: false };
}

const CRITIC_SCHEMA = {
  type: 'object',
  properties: {
    keyword_coverage: { type: 'integer' },
    missing_supported_keywords: { type: 'array', items: { type: 'string' } },
    doubtful_claims: {
      type: 'array',
      items: {
        type: 'object',
        properties: { quote: { type: 'string' }, verdict: { type: 'string', enum: ['invented', 'supported'] }, invented_element: { type: 'string' } },
        required: ['quote', 'verdict', 'invented_element'], additionalProperties: false,
      },
    },
    wrong_company_mentions: { type: 'array', items: { type: 'string' } },
    language_ok: { type: 'boolean' },
  },
  required: ['keyword_coverage', 'missing_supported_keywords', 'doubtful_claims', 'wrong_company_mentions', 'language_ok'],
  additionalProperties: false,
};

// Why: the critic sees the posting, the target company and the full tailored JSON.
function criticCall(ctx, job, tailored, costSoFar) {
  return {
    model_cfg: ctx.models.fast,
    system: __PROMPT_CRITIC__.replace('{{ALLOWED_TITLES}}', allowedTitles(ctx)) + '\n' + ctx.fact_bank,
    user: [`Target company: ${job.company}`, `letter_language: ${letterLanguage(job)}`,
      '', 'POSTING:', job.description || '', '', 'APPLICATION JSON:', JSON.stringify(tailored)].join('\n'),
    schema: CRITIC_SCHEMA,
    max_tokens: 700,
    workflow: 'Process one job', job_id: job.id, step: 'critic',
    cost_so_far: costSoFar, cost_cap: ctx.settings.cost_cap_per_app,
  };
}

// Why: the writer call for first draft and revisions; `extra` carries review findings when revising.
function tailorCall(ctx, job, costSoFar, step, extra) {
  const schema = tailorSchema(ctx);
  return {
    model_cfg: ctx.models.writer,
    system: tailorSystem(ctx),
    user: tailorUser(job) + (extra ? '\n\n' + extra : ''),
    schema,
    max_tokens: 4000,
    workflow: 'Process one job', job_id: job.id, step,
    cost_so_far: costSoFar, cost_cap: ctx.settings.cost_cap_per_app,
  };
}

// Why: bullets must not carry their own symbols; the template paragraph already is a bullet.
function bulletLines(value) {
  return String(value || '').split('\n').map(s => s.replace(/^\s*(?:[-*•–]|\d+[.)])\s*/, '').trim()).filter(Boolean);
}

// Why: deterministic checks the model cannot talk its way around (lengths, bullet counts, banned
//      characters, fact ids that exist). Returns a list of human-readable problems; empty means pass.
function localIssues(ctx, t) {
  const issues = [];
  if (!t) return ['no tailored output'];
  const factIds = new Set((ctx.fact_bank.match(/\bF\d{2}\b/g) || []));
  for (const p of cvPlaceholders(ctx)) {
    const v = String(t[p.key] || '');
    if (!v.trim()) issues.push(`${p.key} is empty`);
    if (p.max_chars && v.length > p.max_chars) issues.push(`${p.key} is ${v.length} chars, limit ${p.max_chars}`);
    if (p.bullets && bulletLines(v).length !== p.bullets) issues.push(`${p.key} has ${bulletLines(v).length} bullets, needs ${p.bullets}`);
  }
  const letter = String(t.cover_letter || '');
  if (!letter.trim()) issues.push('cover_letter is empty');
  if (letter.length > LETTER_LIMIT) issues.push(`cover_letter is ${letter.length} chars, limit ${LETTER_LIMIT}`);
  if (/[—·]/.test(JSON.stringify(t))) issues.push('contains an em dash or middle dot');
  const claims = Array.isArray(t.claims) ? t.claims : [];
  if (!claims.length) issues.push('claims list is empty');
  const badIds = claims.map(c => c.fact_id).filter(id => !factIds.has(String(id).trim()));
  if (badIds.length) issues.push(`claims cite unknown fact ids: ${[...new Set(badIds)].join(', ')}`);
  return issues;
}

// Why: a version passes only if the critic found no invented claims, no wrong company and the right language.
function criticBlocks(c) {
  if (!c) return ['quality check did not run'];
  const out = [];
  const invented = (c.doubtful_claims || []).filter(x => x.verdict === 'invented' && String(x.invented_element || '').trim());
  if (invented.length) out.push('unsupported claims: ' + invented.map(x => `"${x.quote}" (invents: ${x.invented_element})`).join('; '));
  if ((c.wrong_company_mentions || []).length) out.push('wrong company: ' + c.wrong_company_mentions.join('; '));
  if (c.language_ok === false) out.push('cover letter in wrong language');
  return out;
}
