// WHY: The CV template step in one place: the model request, cleaning the model's proposal into the shared
//      cv_placeholders list, finding each proposed text in a CV Doc, and the Docs API requests that turn it into a template.
// UPSTREAM: prompts/setup_propose_cv_placeholders_system.md (inlined at build time by workflow_building_blocks.py); Google Docs documents.get JSON.
// DOWNSTREAM: setup/build_template_call.js, setup/plan_templates.js, setup/plan_cv_edits.js, setup/plan_template_writes.js,
//             n8n/tests/setup_template_rules.test.js.
// @include setup/text_rules.js

const TEMPLATE_PROPOSAL_SCHEMA = {
  type: 'object',
  properties: {
    placeholders: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          key: { type: 'string' }, kind: { type: 'string', enum: ['text', 'bullets'] },
          max_chars: { type: 'integer' }, bullets: { type: 'integer' }, rule: { type: 'string' },
        },
        required: ['key', 'kind', 'max_chars', 'bullets', 'rule'], additionalProperties: false,
      },
    },
    spans: {
      type: 'array',
      items: {
        type: 'object',
        properties: { variant: { type: 'string' }, key: { type: 'string' }, texts: { type: 'array', items: { type: 'string' } } },
        required: ['variant', 'key', 'texts'], additionalProperties: false,
      },
    },
    scoring_profile: { type: 'string' },
    allowed_titles: { type: 'string' },
    cv_variants: {
      type: 'array',
      items: {
        type: 'object', properties: { variant: { type: 'string' }, description: { type: 'string' } },
        required: ['variant', 'description'], additionalProperties: false,
      },
    },
  },
  required: ['placeholders', 'spans', 'scoring_profile', 'allowed_titles', 'cv_variants'], additionalProperties: false,
};

// Why: the writer-role request: all CV texts under their variant names, so one shared placeholder set fits every CV.
function templateProposalCall(modelCfg, cvTexts, targetRoles) {
  const parts = cvTexts.map(cv => `=== CV variant: ${cv.variant} ===\n${cv.text}`);
  parts.push(`TARGET ROLES: ${String(targetRoles || '').trim() || 'not given'}`);
  return {
    model_cfg: modelCfg, system: __PROMPT_SETUP_PLACEHOLDERS__, user: parts.join('\n\n'), schema: TEMPLATE_PROPOSAL_SCHEMA, max_tokens: 8000,
    workflow: 'Huntstack setup', job_id: '', step: 'propose cv placeholders', cost_so_far: 0, cost_cap: 0,
  };
}

// Why: a bullet is a whole text; the list symbol or number in front of it is not part of what the Doc stores.
const stripBulletSymbol = s => String(s || '').replace(/^\s*(?:[-*•–]|\d+[.)])\s+/, '').trim();

// Why: placeholder keys are used inside {{ }} in Docs and as JSON keys, so they are UPPER_SNAKE only.
const normalizeKey = k => String(k || '').trim().toUpperCase().replace(/[^A-Z0-9]+/g, '_').replace(/^_+|_+$/g, '');

const MAX_RULE_CHARS = 200;
const MAX_SCORING_PROFILE_CHARS = 2000;

// Why: the job titles a candidate may claim must be ones the CVs really contain, so only title lines found (any case) in some CV text are kept.
function titlesInCvs(titles, cvTexts) {
  const texts = cvTexts.map(t => t.toLowerCase());
  return String(titles || '').split('\n').map(t => t.trim()).filter(t => t && texts.some(text => text.includes(t.toLowerCase()))).join('\n');
}

// Why: turns the model's proposal into what the Sheet stores: cv_placeholders in the row format the tailor step reads
//      ([{key, max_chars|bullets, rule}]), the exact texts to replace per CV, and the Profile drafts. A placeholder that no CV can fill is dropped.
//      cvTexts is the plain text of every CV, to check allowed_titles against.
function cleanProposal(raw, variants, cvTexts) {
  const spans = Object.fromEntries(variants.map(v => [v, {}]));
  const wanted = new Set();
  for (const s of raw.spans || []) {
    const key = normalizeKey(s.key);
    if (!spans[s.variant] || !key) continue;
    const texts = (s.texts || []).map(stripBulletSymbol).filter(Boolean);
    if (texts.length) { spans[s.variant][key] = texts; wanted.add(key); }
  }
  const placeholders = [];
  for (const p of raw.placeholders || []) {
    const key = normalizeKey(p.key);
    if (!/^[A-Z][A-Z0-9_]*$/.test(key) || !wanted.has(key) || placeholders.some(x => x.key === key)) continue;
    const rule = cleanText(p.rule, MAX_RULE_CHARS);
    if (p.kind === 'bullets') {
      placeholders.push({ key, bullets: Math.min(8, Math.max(1, Math.round(Number(p.bullets) || 0))), rule });
    } else {
      const longest = Math.max(...variants.map(v => ((spans[v][key] || [''])[0]).length));
      placeholders.push({ key, max_chars: Math.max(Math.round(Number(p.max_chars) || 0), longest), rule });
    }
  }
  if (!placeholders.length) return { error: 'the model proposed no placeholder it could locate in the CVs' };
  const keys = new Set(placeholders.map(p => p.key));
  for (const v of variants) for (const k of Object.keys(spans[v])) if (!keys.has(k)) delete spans[v][k];
  const described = (raw.cv_variants || []).filter(c => variants.includes(c.variant))
    .map(c => `- ${c.variant}: ${cleanText(c.description, 150)}`);
  const profile = cleanText(raw.scoring_profile, MAX_SCORING_PROFILE_CHARS, true);
  return {
    placeholders, spans,
    profile: {
      cv_placeholders: JSON.stringify(placeholders), cv_variants: variants.join(', '),
      scoring_profile: cleanText(described.length ? `${profile}\n\nCV variants:\n${described.join('\n')}` : profile, MAX_SCORING_PROFILE_CHARS, true),
      allowed_titles: titlesInCvs(raw.allowed_titles, cvTexts),
    },
  };
}

// Why: every paragraph of a Doc with its index range and text, including paragraphs inside tables.
function paragraphsOf(doc) {
  const out = [];
  const walk = content => {
    for (const el of content || []) {
      if (el.paragraph) {
        const text = (el.paragraph.elements || []).map(x => (x.textRun && x.textRun.content) || '').join('').replace(/\n$/, '');
        out.push({ start: el.startIndex, end: el.endIndex, text });
      } else if (el.table) {
        for (const row of el.table.tableRows || []) for (const cell of row.tableCells || []) walk(cell.content);
      }
    }
  };
  walk(doc.body && doc.body.content);
  return out;
}

// Why: replaceAllText changes every occurrence, so a text is only safe to replace when it occurs exactly once.
const countOccurrences = (paragraphs, text) => paragraphs.reduce((n, p) => n + p.text.split(text).length - 1, 0);

// Why: the Docs requests that turn one CV Doc copy into a template: a single text becomes {{KEY}}; for a bullet group the
//      first bullet becomes {{KEY}} and the other bullets (whole paragraphs) are deleted. A text that is not found exactly once
//      is skipped and reported. Deletions come first, last paragraph first, so earlier indexes stay valid.
function planCvEdits(doc, spansByKey, placeholders) {
  const paragraphs = paragraphsOf(doc);
  const docEnd = Math.max(0, ...paragraphs.map(p => p.end));
  const deletions = [];
  const replacements = [];
  const missing = [];
  let total = 0;
  const skip = (key, text, reason) => missing.push({ key, text: text.slice(0, 60), reason });
  for (const p of placeholders) {
    const texts = spansByKey[p.key] || [];
    total += texts.length;
    texts.forEach((text, i) => {
      const n = countOccurrences(paragraphs, text);
      if (n !== 1) return skip(p.key, text, n ? `found ${n} times` : 'not found');
      if (i === 0) return replacements.push({ key: p.key, text });
      const para = paragraphs.find(x => x.text.trim() === text);
      if (!para) return skip(p.key, text, 'not a whole paragraph');
      deletions.push({ key: p.key, text, start: para.start, end: para.end >= docEnd ? para.end - 1 : para.end });
    });
  }
  deletions.sort((a, b) => b.start - a.start);
  const meta = [...deletions.map(d => ({ kind: 'delete', key: d.key, text: d.text })), ...replacements.map(r => ({ kind: 'replace', key: r.key, text: r.text }))];
  const requests = [
    ...deletions.map(d => ({ deleteContentRange: { range: { startIndex: d.start, endIndex: d.end } } })),
    ...replacements.map(r => ({ replaceAllText: { containsText: { text: r.text, matchCase: true }, replaceText: `{{${r.key}}}` } })),
  ];
  return { requests, meta, missing, found: meta.length, total };
}

// Why: a CV that yields fewer than half of its proposed texts is a poor base; the built-in template is used instead.
const usesOriginal = plan => plan.total > 0 && plan.found * 2 >= plan.total;

// Why: after the batchUpdate, a replace whose reply says 0 occurrences did not take; keys that did are the template's placeholders.
function templateOutcome(plan, replies) {
  const replaced = new Set();
  const missing = [...plan.missing];
  plan.meta.forEach((m, i) => {
    if (m.kind !== 'replace') return;
    const changed = ((replies[i] || {}).replaceAllText || {}).occurrencesChanged || 0;
    if (changed > 0) replaced.add(m.key); else missing.push({ key: m.key, text: m.text.slice(0, 60), reason: 'replace changed nothing' });
  });
  return { replaced_keys: [...replaced], missing_spans: missing };
}

// Why: the built-in template: a heading and one {{KEY}} line per placeholder (bulleted for bullet groups), written into an empty Doc.
function fallbackTemplateRequests(placeholders) {
  let text = '';
  const headings = [];
  const bulletLines = [];
  for (const p of placeholders) {
    const heading = p.key.charAt(0) + p.key.slice(1).toLowerCase().replace(/_/g, ' ');
    headings.push({ startIndex: 1 + text.length, endIndex: 1 + text.length + heading.length + 1 });
    text += heading + '\n';
    const line = `{{${p.key}}}`;
    if (p.bullets) bulletLines.push({ startIndex: 1 + text.length, endIndex: 1 + text.length + line.length + 1 });
    text += line + '\n';
  }
  return [
    { insertText: { location: { index: 1 }, text } },
    ...headings.map(range => ({ updateParagraphStyle: { range, paragraphStyle: { namedStyleType: 'HEADING_2' }, fields: 'namedStyleType' } })),
    ...bulletLines.map(range => ({ createParagraphBullets: { range, bulletPreset: 'BULLET_DISC_CIRCLE_SQUARE' } })),
  ];
}
