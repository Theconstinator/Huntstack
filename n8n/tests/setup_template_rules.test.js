// WHY: Guards the CV template step: cleaning the model's proposal into cv_placeholders, locating texts exactly once in a Doc,
//      the Docs requests (replace, delete extra bullets last-first), the half-found fallback rule and the built-in template.
// UPSTREAM: n8n/src/setup/template_rules.js. DOWNSTREAM: none. Run: node --test n8n/tests/setup_template_rules.test.js
const test = require('node:test');
const assert = require('node:assert');
const { loadSetup } = require('./load_setup_helpers');

const { cleanProposal, titlesInCvs, planCvEdits, usesOriginal, templateOutcome, fallbackTemplateRequests, paragraphsOf, stripBulletSymbol } = loadSetup(
  ['setup/template_rules.js'], ['cleanProposal', 'titlesInCvs', 'planCvEdits', 'usesOriginal', 'templateOutcome', 'fallbackTemplateRequests', 'paragraphsOf', 'stripBulletSymbol']);

// Why: a Docs JSON with one paragraph per line, indexes counted like the real API (text plus newline).
function docOf(lines) {
  let index = 1;
  return { body: { content: lines.map((text) => {
    const el = { startIndex: index, endIndex: index + text.length + 1, paragraph: { elements: [{ textRun: { content: text + '\n' } }] } };
    index += text.length + 1;
    return el;
  }) } };
}

const raw = {
  placeholders: [
    { key: 'headline', kind: 'text', max_chars: 20, bullets: 0, rule: 'one line — role' },
    { key: 'JOB_ONE_BULLETS', kind: 'bullets', max_chars: 0, bullets: 3, rule: 'achievements' },
    { key: 'UNUSED', kind: 'text', max_chars: 10, bullets: 0, rule: 'x' },
    { key: 'headline', kind: 'text', max_chars: 5, bullets: 0, rule: 'duplicate' },
  ],
  spans: [
    { variant: 'a', key: 'HEADLINE', texts: ['Data Analyst with a long headline'] },
    { variant: 'a', key: 'JOB_ONE_BULLETS', texts: ['- Built reports', '2) Cut costs'] },
    { variant: 'b', key: 'headline', texts: [] },
    { variant: 'zzz', key: 'HEADLINE', texts: ['ignored variant'] },
  ],
  scoring_profile: 'Analyst.', allowed_titles: 'Data Analyst\n\n Consultant ', cv_variants: [{ variant: 'a', description: 'analytics' }, { variant: 'b', description: 'consulting' }],
};

test('cleanProposal builds one shared cv_placeholders list in the tailor-step row format', () => {
  const p = cleanProposal(raw, ['a', 'b'], ['Jane. Data Analyst at Acme', 'Consultant at Beta']);
  assert.deepStrictEqual(p.placeholders, [
    { key: 'HEADLINE', max_chars: 33, rule: 'one line, role' },
    { key: 'JOB_ONE_BULLETS', bullets: 3, rule: 'achievements' },
  ]);
  assert.deepStrictEqual(p.spans.a, { HEADLINE: ['Data Analyst with a long headline'], JOB_ONE_BULLETS: ['Built reports', 'Cut costs'] });
  assert.deepStrictEqual(p.spans.b, {});
  assert.strictEqual(JSON.parse(p.profile.cv_placeholders).length, 2);
  assert.strictEqual(p.profile.cv_variants, 'a, b');
  assert.strictEqual(p.profile.allowed_titles, 'Data Analyst\nConsultant');
  assert.ok(p.profile.scoring_profile.endsWith('CV variants:\n- a: analytics\n- b: consulting'));
});

test('cleanProposal reports a proposal with nothing locatable', () => {
  assert.ok(cleanProposal({ placeholders: raw.placeholders, spans: [] }, ['a'], ['x']).error);
});

test('titles not found in any CV text are dropped, rules and the scoring profile are capped', () => {
  assert.strictEqual(titlesInCvs('Data Analyst\nHead of Everything\nconsultant', ['Data analyst at Acme', 'Consultant']), 'Data Analyst\nconsultant');
  const p = cleanProposal({ ...raw, scoring_profile: 'x'.repeat(5000), placeholders: [{ ...raw.placeholders[0], rule: 'r'.repeat(500) }, raw.placeholders[1]] }, ['a', 'b'], ['']);
  assert.strictEqual(p.placeholders[0].rule.length, 200);
  assert.ok(p.profile.scoring_profile.length <= 2000);
});

test('stripBulletSymbol removes list symbols and numbers only at the start', () => {
  assert.strictEqual(stripBulletSymbol('• Did 5 - things'), 'Did 5 - things');
  assert.strictEqual(stripBulletSymbol('1. First'), 'First');
});

test('a unique text becomes {{KEY}}; extra bullets are deleted last paragraph first; first bullet becomes {{KEY}}', () => {
  const doc = docOf(['Jane Doe', 'Data Analyst', 'Built reports', 'Cut costs', 'Trained staff', 'Education']);
  const plan = planCvEdits(doc, { HEADLINE: ['Data Analyst'], BULLETS: ['Built reports', 'Cut costs', 'Trained staff'] },
    [{ key: 'HEADLINE', max_chars: 20 }, { key: 'BULLETS', bullets: 3 }]);
  assert.deepStrictEqual(plan.requests, [
    { deleteContentRange: { range: { startIndex: 47, endIndex: 61 } } },
    { deleteContentRange: { range: { startIndex: 37, endIndex: 47 } } },
    { replaceAllText: { containsText: { text: 'Data Analyst', matchCase: true }, replaceText: '{{HEADLINE}}' } },
    { replaceAllText: { containsText: { text: 'Built reports', matchCase: true }, replaceText: '{{BULLETS}}' } },
  ]);
  assert.strictEqual(plan.found, 4);
  assert.strictEqual(plan.total, 4);
  assert.deepStrictEqual(plan.missing, []);
  assert.ok(usesOriginal(plan));
});

test('texts not found exactly once are skipped and reported', () => {
  const doc = docOf(['Python and SQL', 'Python', 'x']);
  const plan = planCvEdits(doc, { A: ['Python'], B: ['absent text'], C: ['SQL'] }, [{ key: 'A' }, { key: 'B' }, { key: 'C' }]);
  assert.deepStrictEqual(plan.missing, [
    { key: 'A', text: 'Python', reason: 'found 2 times' }, { key: 'B', text: 'absent text', reason: 'not found' }]);
  assert.strictEqual(plan.found, 1);
  assert.ok(usesOriginal(plan) === false);
});

test('a later bullet that is not a whole paragraph is skipped, not deleted', () => {
  const doc = docOf(['Built reports', 'Cut costs by a lot']);
  const plan = planCvEdits(doc, { B: ['Built reports', 'Cut costs'] }, [{ key: 'B', bullets: 2 }]);
  assert.deepStrictEqual(plan.missing.map((m) => m.reason), ['not a whole paragraph']);
  assert.strictEqual(plan.requests.length, 1);
});

test('the last paragraph keeps its final newline when deleted', () => {
  const doc = docOf(['Keep', 'First bullet', 'Last bullet']);
  const plan = planCvEdits(doc, { B: ['First bullet', 'Last bullet'] }, [{ key: 'B', bullets: 2 }]);
  assert.deepStrictEqual(plan.requests[0], { deleteContentRange: { range: { startIndex: 19, endIndex: 30 } } });
});

test('paragraphsOf includes paragraphs inside tables', () => {
  const doc = { body: { content: [{ table: { tableRows: [{ tableCells: [{ content: docOf(['In cell']).body.content }] }] } }] } };
  assert.deepStrictEqual(paragraphsOf(doc).map((p) => p.text), ['In cell']);
});

test('fewer than half of the texts found, or none provided, means the built-in template is used', () => {
  assert.strictEqual(usesOriginal({ found: 1, total: 3 }), false);
  assert.strictEqual(usesOriginal({ found: 2, total: 4 }), true);
  assert.strictEqual(usesOriginal({ found: 0, total: 0 }), false);
});

test('templateOutcome moves a replace that changed nothing into missing_spans', () => {
  const plan = { missing: [], meta: [{ kind: 'delete', key: 'B', text: 'x' }, { kind: 'replace', key: 'A', text: 'aa' }, { kind: 'replace', key: 'B', text: 'bb' }] };
  const out = templateOutcome(plan, [{}, { replaceAllText: { occurrencesChanged: 1 } }, { replaceAllText: {} }]);
  assert.deepStrictEqual(out.replaced_keys, ['A']);
  assert.deepStrictEqual(out.missing_spans, [{ key: 'B', text: 'bb', reason: 'replace changed nothing' }]);
});

test('built-in template writes a heading and a {{KEY}} line per placeholder, bullets for bullet groups, at the right indexes', () => {
  const reqs = fallbackTemplateRequests([{ key: 'HEADLINE', max_chars: 50 }, { key: 'JOB_BULLETS', bullets: 3 }]);
  const text = reqs[0].insertText.text;
  assert.strictEqual(text, 'Headline\n{{HEADLINE}}\nJob bullets\n{{JOB_BULLETS}}\n');
  const bullet = reqs.find((r) => r.createParagraphBullets).createParagraphBullets.range;
  assert.strictEqual(text.slice(bullet.startIndex - 1, bullet.endIndex - 1), '{{JOB_BULLETS}}\n');
  const heading = reqs.filter((r) => r.updateParagraphStyle).map((r) => text.slice(r.updateParagraphStyle.range.startIndex - 1, r.updateParagraphStyle.range.endIndex - 1));
  assert.deepStrictEqual(heading, ['Headline\n', 'Job bullets\n']);
});
