// WHY: The fact bank step in one place: the model request, and turning the model's facts into numbered "Fnn: fact (source: variant)" lines.
// UPSTREAM: prompts/setup_extract_fact_bank_system.md (inlined at build time by workflow_building_blocks.py).
// DOWNSTREAM: setup/build_fact_bank_call.js, setup/plan_fact_bank_doc.js, n8n/tests/setup_fact_bank_rules.test.js.
// @include setup/text_rules.js

const FACT_BANK_SCHEMA = {
  type: 'object',
  properties: {
    facts: {
      type: 'array',
      items: {
        type: 'object',
        properties: { fact: { type: 'string' }, source: { type: 'string' } },
        required: ['fact', 'source'], additionalProperties: false,
      },
    },
  },
  required: ['facts'], additionalProperties: false,
};

// Why: the writer-role request: every CV text under its variant name, plus facts the owner typed in themselves.
function factBankCall(modelCfg, cvTexts, extraFacts) {
  const parts = cvTexts.map(cv => `=== CV variant: ${cv.variant} ===\n${cv.text}`);
  if (String(extraFacts || '').trim()) parts.push(`=== OWNER-STATED FACTS ===\n${String(extraFacts).trim()}`);
  return {
    model_cfg: modelCfg, system: __PROMPT_SETUP_FACTS__, user: parts.join('\n\n'), schema: FACT_BANK_SCHEMA, max_tokens: 8000,
    workflow: 'Huntstack setup', job_id: '', step: 'extract fact bank', cost_so_far: 0, cost_cap: 0,
  };
}

// Why: facts that differ only in case or punctuation are the same fact; the first one is kept.
const factKey = text => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

// Why: compares fact and source text without case, accents-as-composed or spacing differences.
const normalizeForMatch = s => String(s || '').normalize('NFKC').toLowerCase().replace(/\s+/g, ' ');

// Why: words too common to show that a fact comes from the source (English and German, 4+ letters; shorter words are not counted anyway).
const STOPWORDS = new Set(['that', 'with', 'from', 'this', 'have', 'been', 'were', 'their', 'they', 'them', 'into', 'over', 'also', 'more', 'than',
  'will', 'which', 'while', 'about', 'using', 'used', 'für', 'eine', 'einer', 'eines', 'nicht', 'auch', 'nach', 'wird', 'wurde', 'sind', 'oder',
  'sowie', 'über', 'worked', 'responsible', 'managed', 'leading', 'working', 'developed', 'built']);
const MIN_CONTENT_WORD_SHARE = 0.6;
const escapeRegExp = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// Why: a fact may not add anything the source does not say, so it fails (and the tokens that failed are returned) when
//      - a number is not in the source as a whole number (5 does not match 15 or 2015), or
//      - a capitalised word (names, tools, places; the sentence's first word is skipped) is not in the source, or
//      - fewer than 60% of its content words (4+ letters, not a stopword) appear in the source.
function unsupportedTokens(fact, sourceText) {
  const source = normalizeForMatch(sourceText);
  const capitalised = fact.match(/\p{Lu}[\p{L}\p{N}]*/gu) || [];
  if (capitalised.length && fact.search(/\p{Lu}/u) === 0) capitalised.shift();
  const numbers = (fact.match(/\d+(?:[.,]\d+)*/g) || []).filter(n => !new RegExp(`(?<![\\d.])${escapeRegExp(n)}(?!\\d)`).test(source));
  const words = (normalizeForMatch(fact).match(/\p{L}{4,}/gu) || []).filter(word => !STOPWORDS.has(word));
  const absent = words.filter(word => !source.includes(word));
  const wordsFail = words.length > 0 && (words.length - absent.length) / words.length < MIN_CONTENT_WORD_SHARE;
  return [...numbers, ...capitalised.filter(t => !source.includes(t.toLowerCase())), ...(wordsFail ? absent : [])];
}

// Why: splits the model's facts into verified ones (numbered F01, F02, ... in order) and ones to review (source unknown, or a number,
//      a name or too many content words missing from the source; see unsupportedTokens). sourceTexts maps a CV variant, and "owner", to the text a fact may come from.
function reviewFacts(facts, sourceTexts) {
  const seen = new Set();
  const verified = [];
  const unverified = [];
  for (const f of facts || []) {
    const text = cleanText(f.fact, 500);
    if (!text || seen.has(factKey(text))) continue;
    seen.add(factKey(text));
    const source = String(f.source || '').trim();
    const known = Object.prototype.hasOwnProperty.call(sourceTexts, source);
    const missing = known ? unsupportedTokens(text, sourceTexts[source]) : ['source is not a CV variant'];
    if (missing.length) unverified.push({ text, source: source || 'unknown', missing });
    else verified.push({ id: 'F' + String(verified.length + 1).padStart(2, '0'), text, source });
  }
  return { verified, unverified };
}

// Why: the fact bank Doc text: "Fnn: fact (source: variant)" lines, then the unverified ones under a heading, without ids so no claim can cite them.
function formatFactBank({ verified, unverified }) {
  const lines = verified.map(f => `${f.id}: ${f.text} (source: ${f.source})`);
  if (unverified.length) lines.push('', 'UNVERIFIED, review', ...unverified.map(f => `- ${f.text} (source: ${f.source})`));
  return lines.join('\n');
}
