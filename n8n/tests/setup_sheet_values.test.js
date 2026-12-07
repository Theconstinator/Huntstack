// WHY: Guards the Sheet read and write helpers: rows as objects, models by role, and key/value writes that update in place or append.
// UPSTREAM: n8n/src/setup/sheet_values.js. DOWNSTREAM: none. Run: node --test n8n/tests/setup_sheet_values.test.js
const test = require('node:test');
const assert = require('node:assert');
const { loadSetup } = require('./load_setup_helpers');

const { rowsFromValues, modelsByRole, keyValueObject, valuesByTab, planKeyValueWrites } = loadSetup(
  ['setup/sheet_values.js'], ['rowsFromValues', 'modelsByRole', 'keyValueObject', 'valuesByTab', 'planKeyValueWrites']);

test('rowsFromValues maps short rows onto the header and handles an empty tab', () => {
  assert.deepStrictEqual(rowsFromValues([['key', 'value', 'note'], ['a', '1']]), [{ key: 'a', value: '1', note: '' }]);
  assert.deepStrictEqual(rowsFromValues(undefined), []);
  assert.deepStrictEqual(rowsFromValues([]), []);
});

test('modelsByRole skips rows without provider or model', () => {
  const values = [['role', 'provider', 'model'], ['fast', 'anthropic', 'm'], ['writer', '', 'x']];
  assert.deepStrictEqual(Object.keys(modelsByRole(values)), ['fast']);
});

test('keyValueObject ignores rows without a key', () => {
  assert.deepStrictEqual(keyValueObject([['key', 'value'], ['a', 'x'], ['', 'y']]), { a: 'x' });
});

test('valuesByTab pairs ranges with tabs in request order', () => {
  assert.deepStrictEqual(valuesByTab(['Settings', 'Profile'], { valueRanges: [{ values: [['key']] }, {}] }), { Settings: [['key']], Profile: [] });
});

test('existing key: only its value cell is rewritten; new keys are appended below the last row', () => {
  const columns = { Settings: [['key'], ['paused'], ['fact_bank_doc']], Profile: [['key'], ['scoring_profile']] };
  const plan = planKeyValueWrites(columns, [
    { tab: 'Settings', key: 'fact_bank_doc', value: 'DOC' },
    { tab: 'Settings', key: 'template_a', value: 'T1' },
    { tab: 'Settings', key: 'template_b', value: 'T2' },
    { tab: 'Profile', key: 'scoring_profile', value: 'text' },
  ]);
  assert.strictEqual(plan.valueInputOption, 'RAW');
  assert.deepStrictEqual(plan.data, [
    { range: "'Settings'!B3", values: [['DOC']] },
    { range: "'Settings'!A4:B4", values: [['template_a', 'T1']] },
    { range: "'Settings'!A5:B5", values: [['template_b', 'T2']] },
    { range: "'Profile'!B2", values: [['text']] },
  ]);
});

test('writing the same key twice keeps the last value, once', () => {
  const plan = planKeyValueWrites({ Settings: [['key']] }, [{ tab: 'Settings', key: 'k', value: 'one' }, { tab: 'Settings', key: 'k', value: 'two' }]);
  assert.deepStrictEqual(plan.data, [{ range: "'Settings'!A2:B2", values: [['k', 'two']] }]);
});
