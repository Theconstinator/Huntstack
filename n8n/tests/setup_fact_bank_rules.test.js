// WHY: Guards the fact bank text: numbering F01.., duplicate removal, the "Fnn: fact (source: variant)" line format and reading it back.
// UPSTREAM: n8n/src/setup/fact_bank_rules.js. DOWNSTREAM: none. Run: node --test n8n/tests/setup_fact_bank_rules.test.js
const test = require('node:test');
const assert = require('node:assert');
const { loadSetup } = require('./load_setup_helpers');

const { reviewFacts, formatFactBank, unsupportedTokens, factBankCall } = loadSetup(
  ['setup/fact_bank_rules.js'], ['reviewFacts', 'formatFactBank', 'unsupportedTokens', 'factBankCall']);

const SOURCES = { analyst: 'Data Analyst at Acme GmbH, 2019 to 2022. Built dashboards in Power BI. Led a team. German C1.', owner: 'I speak French (B2).' };

test('verified facts are numbered in order, in the documented line format', () => {
  const review = reviewFacts([{ fact: 'Worked at Acme GmbH 2019', source: 'analyst' }, { fact: 'Speak French B2', source: 'owner' }], SOURCES);
  assert.strictEqual(formatFactBank(review), 'F01: Worked at Acme GmbH 2019 (source: analyst)\nF02: Speak French B2 (source: owner)');
});

test('duplicates differing in case or punctuation are dropped, empty facts too, banned characters removed', () => {
  const review = reviewFacts([
    { fact: 'Built dashboards', source: 'analyst' }, { fact: 'built dashboards.', source: 'analyst' }, { fact: '  ', source: 'analyst' },
    { fact: 'Built dashboards in Power BI \u2014 daily', source: 'analyst' },
  ], SOURCES);
  assert.deepStrictEqual(review.verified.map((f) => f.text), ['Built dashboards', 'Built dashboards in Power BI, daily']);
});

test('a number or capitalised word missing from the source makes the fact unverified, without an id', () => {
  const review = reviewFacts([
    { fact: 'Built dashboards in Tableau', source: 'analyst' }, { fact: 'Worked at Acme GmbH 2021', source: 'analyst' },
    { fact: 'Built dashboards', source: 'unknown_cv' }, { fact: 'Built dashboards', source: 'owner' }, { fact: 'Led a team', source: 'analyst' },
  ], SOURCES);
  assert.deepStrictEqual(review.verified.map((f) => f.text), ['Led a team']);
  assert.deepStrictEqual(review.unverified.map((f) => f.text), ['Built dashboards in Tableau', 'Worked at Acme GmbH 2021', 'Built dashboards']);
  const text = formatFactBank(review);
  assert.ok(text.startsWith('F01: Led a team (source: analyst)\n\nUNVERIFIED, review\n- Built dashboards in Tableau (source: analyst)'));
  assert.ok(!/F02/.test(text));
});

test('numbers must match whole: 5 is not in 15 or 2015', () => {
  const source = 'Managed a team of 15 people at Beta since 2015.';
  assert.deepStrictEqual(unsupportedTokens('Managed a team of 5 people', source), ['5']);
  assert.deepStrictEqual(unsupportedTokens('Managed a team of 15 people', source), []);
  assert.deepStrictEqual(unsupportedTokens('Rated 2.5 points', 'Rated 2.5 points'), []);
  assert.deepStrictEqual(unsupportedTokens('Rated 5 points', 'Rated 2.5 points'), ['5']);
});

test('a fact whose content words mostly do not appear in the source is unverified, even without numbers or names', () => {
  const source = 'Data Analyst at Acme. Built dashboards in Power BI and reported to the board.';
  assert.ok(unsupportedTokens('Expert in machine learning and team leadership', source).length > 0);
  assert.deepStrictEqual(unsupportedTokens('Built dashboards in Power BI', source), []);
  assert.deepStrictEqual(reviewFacts([{ fact: 'Expert in machine learning and team leadership', source: 'a' }], { a: source }).verified, []);
});

test('unsupportedTokens skips the sentence-initial word and compares without case', () => {
  assert.deepStrictEqual(unsupportedTokens('Speak German C1', 'speak german (c1)'), []);
  assert.deepStrictEqual(unsupportedTokens('Used Python for 5 years', 'used python for 3 years'), ['5']);
});

test('model call carries every CV under its variant name and the owner facts', () => {
  const call = factBankCall({ role: 'writer' }, [{ variant: 'a', text: 'CV A' }, { variant: 'b', text: 'CV B' }], 'I speak French');
  assert.ok(call.user.includes('=== CV variant: a ===\nCV A'));
  assert.ok(call.user.includes('=== OWNER-STATED FACTS ===\nI speak French'));
  assert.strictEqual(call.system, 'FACTS PROMPT');
  assert.deepStrictEqual(call.schema.required, ['facts']);
  assert.ok(!factBankCall({}, [{ variant: 'a', text: 'x' }], '  ').user.includes('OWNER'));
});
