// WHY: Guards the shared text clean-up and the size cap on CV text sent to a model.
// UPSTREAM: n8n/src/setup/text_rules.js. DOWNSTREAM: none. Run: node --test n8n/tests/setup_text_rules.test.js
const test = require('node:test');
const assert = require('node:assert');
const { loadSetup } = require('./load_setup_helpers');

const { cleanText, capCvTexts } = loadSetup(['setup/text_rules.js'], ['cleanText', 'capCvTexts']);

test('cleanText removes em dashes and middle dots, collapses whitespace and caps the length', () => {
  assert.strictEqual(cleanText('  one \u2014 two\n three \u00b7 four ', 100), 'one, two three, four');
  assert.strictEqual(cleanText('abcdef', 3), 'abc');
  assert.strictEqual(cleanText(undefined, 5), '');
});

test('multiline cleanText keeps line breaks but limits blank lines', () => {
  assert.strictEqual(cleanText('a  b\n\n\n\nc', 100, true), 'a b\n\nc');
});

test('capCvTexts gives each CV an equal share and reports the cut ones', () => {
  const out = capCvTexts([{ variant: 'a', text: 'x'.repeat(30) }, { variant: 'b', text: 'y'.repeat(10) }], 40);
  assert.deepStrictEqual(out.texts.map((t) => t.text.length), [20, 10]);
  assert.deepStrictEqual(out.truncated, ['a']);
});
