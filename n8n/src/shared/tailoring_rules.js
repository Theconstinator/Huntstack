// WHY: The tailor, critic, revision and final-decision steps must share one definition of the request,
//      the output schemas and the format checks. Included at build time by `// @include shared/tailoring_rules.js`.
// UPSTREAM: prompts/tailor_cv_and_letter_system.md and prompts/critic_check_application_system.md (inlined by
//           workflow_building_blocks.py as __PROMPT_TAILOR__ / __PROMPT_CRITIC__); the Profile tab rows `cv_placeholders`, `allowed_titles`, `banned_phrases`;
//           TECH_TERMS and mentionsTech from shared/tech_terms.js.
// DOWNSTREAM: process_job/build_tailor_call.js, build_critic_call.js, build_revision_call.js,
//             build_recheck_call.js, decide_final_version.js.

// @include shared/tech_terms.js

const LETTER_LIMIT = 1800;

// Why: phrases that point out a missing requirement or apologise for it make a recruiter stop reading, so a letter containing one is revised.
const SELF_UNDERMINING = ['ehrlich gesagt', 'to be honest', 'keine erfahrung', 'no experience',
  'not my focus', 'nicht mein schwerpunkt', 'neues terrain'];
// Why: ASCII transliterations of umlauts that a German letter must not contain.
const ASCII_UMLAUTS = /\b(fuer|ueber|Gruess\w*|Gespraech\w*|grosse[mn]?|moechte\w*|koennen|waere\w*)\b/i;
// Why: a native-level language claim is flagged unless the fact bank itself states it.
const NATIVE_CLAIM = /muttersprach|native (?:speaker|level|proficiency)/i;

// Why: the letter language name given to the model, from the job's detected language code.
function letterLanguage(job) {
  return job.language === 'de' ? 'German' : 'English';
}

// Why: stock closing formulas recur across letters and read as templated; the phrases are private, so they live in the
//      Profile row banned_phrases (one per line, case-insensitive substrings; an empty row means no check).
function bannedPhrases(ctx) {
  return String(ctx.profile.banned_phrases || '').split('\n').map(s => s.trim().toLowerCase()).filter(Boolean);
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
    : `at most ${p.max_chars} characters (aim for about ${Math.floor(p.max_chars * 0.9)}), ${p.rule}`)).join('\n');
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
    self_undermining: { type: 'array', items: { type: 'string' } },
  },
  required: ['keyword_coverage', 'missing_supported_keywords', 'doubtful_claims', 'wrong_company_mentions', 'language_ok', 'self_undermining'],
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
    max_tokens: 1200,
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

// Why: a field a few characters over its limit (live case: 71 of 70) should be trimmed, not parked; up to 15% over is trimmed
//      at the last word boundary with trailing separators dropped, and anything longer still fails the length check.
//      Only fields with max_chars are touched: bullets have counts, cover letters are never cut.
function trimOverlong(ctx, t) {
  const out = { ...t };
  for (const p of cvPlaceholders(ctx)) {
    const v = typeof out[p.key] === 'string' ? out[p.key] : '';
    if (!p.max_chars || v.length <= p.max_chars || v.length > p.max_chars * 1.15) continue;
    let cut = v.slice(0, p.max_chars);
    if (!/\s/.test(v[p.max_chars])) cut = cut.replace(/\s*\S*$/, '');
    cut = cut.replace(/[\s|,\-:;–]+$/, '');
    if (cut) out[p.key] = cut;
  }
  return out;
}

// Why: deterministic checks the model cannot talk its way around (lengths, bullet counts, banned
//      characters, fact ids that exist, German letter spelling, no pointing out gaps). Returns a list of human-readable problems; empty means pass.
function localIssues(ctx, t, job) {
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
  const written = JSON.stringify(t);
  if (/[—·]/.test(written)) issues.push('contains an em dash or middle dot');
  const lowerLetter = letter.toLowerCase();
  const undermining = SELF_UNDERMINING.filter(p => lowerLetter.includes(p));
  if (undermining.length) issues.push(`cover_letter points out a gap or hedges: ${undermining.join(', ')}`);
  if (letterLanguage(job) === 'German') {
    if (!/[äöüß]/i.test(letter)) issues.push('German cover_letter has no umlauts or ß; write ä, ö, ü, ß instead of ae, oe, ue, ss');
    const ascii = letter.match(ASCII_UMLAUTS);
    if (ascii) issues.push(`German cover_letter uses ASCII transliteration "${ascii[0]}"; write real umlauts and ß`);
  }
  if (NATIVE_CLAIM.test(written) && !NATIVE_CLAIM.test(ctx.fact_bank)) issues.push('claims native-level language skill not in the fact bank; keep the language level exactly as stated there');
  if (bannedPhrases(ctx).some(p => lowerLetter.includes(p))) issues.push('cover_letter uses a banned stock phrase; write a sentence specific to this job');
  const unknownTech = TECH_TERMS.filter(x => mentionsTech(written, x) && !mentionsTech(ctx.fact_bank, x));
  if (unknownTech.length) issues.push(`mentions technologies not in the fact bank: ${unknownTech.join(', ')}`);
  const claims = Array.isArray(t.claims) ? t.claims : [];
  if (!claims.length) issues.push('claims list is empty');
  const badIds = claims.map(c => c.fact_id).filter(id => !factIds.has(String(id).trim()));
  if (badIds.length) issues.push(`claims cite unknown fact ids: ${[...new Set(badIds)].join(', ')}`);
  return issues;
}

// Why: a version passes only if the critic found no invented claims, no wrong company, the right language and no pointing out of gaps.
function criticBlocks(c) {
  if (!c) return ['quality check did not run'];
  const out = [];
  const invented = (c.doubtful_claims || []).filter(x => x.verdict === 'invented' && String(x.invented_element || '').trim());
  if (invented.length) out.push('unsupported claims: ' + invented.map(x => `"${x.quote}" (invents: ${x.invented_element})`).join('; '));
  if ((c.wrong_company_mentions || []).length) out.push('wrong company: ' + c.wrong_company_mentions.join('; '));
  if (c.language_ok === false) out.push('cover letter in wrong language');
  if ((c.self_undermining || []).length) out.push('points out a missing requirement or hedges: ' + c.self_undermining.map(q => `"${q}"`).join('; '));
  return out;
}
