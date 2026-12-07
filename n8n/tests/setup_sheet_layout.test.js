// WHY: Guards the Sheet the setup wizard creates: every schema tab with its headers, defaults overridden by the request, no stray keys.
// UPSTREAM: n8n/src/setup/sheet_layout.js, n8n/sheet_schema.json. DOWNSTREAM: none. Run: node --test n8n/tests/setup_sheet_layout.test.js
const test = require('node:test');
const assert = require('node:assert');
const { loadSetup } = require('./load_setup_helpers');

const { SHEET_SCHEMA, tabSetupRequests, initialSheetValues, unknownKeys, cellText } = loadSetup(
  ['setup/sheet_layout.js'], ['SHEET_SCHEMA', 'tabSetupRequests', 'initialSheetValues', 'unknownKeys', 'cellText']);

const models = [{ role: 'fast', provider: 'p', model: 'm1' }, { role: 'writer', provider: 'p', model: 'm2', input_usd_mtok: 2 }];

test('tab requests rename the first tab and add the others in schema order, each with a frozen header row', () => {
  const requests = tabSetupRequests(SHEET_SCHEMA);
  assert.strictEqual(requests.length, SHEET_SCHEMA.tabs.length);
  assert.deepStrictEqual(requests[0].updateSheetProperties.properties, { sheetId: 0, title: SHEET_SCHEMA.tabs[0].name, gridProperties: { frozenRowCount: 1 } });
  assert.deepStrictEqual(requests.slice(1).map((r) => r.addSheet.properties.title), SHEET_SCHEMA.tabs.slice(1).map((t) => t.name));
  assert.ok(requests.slice(1).every((r) => r.addSheet.properties.gridProperties.frozenRowCount === 1));
});

test('every tab gets its exact header row, quoted range for tab names with spaces', () => {
  const data = initialSheetValues(SHEET_SCHEMA, { models }, 'FOLDER12345');
  assert.strictEqual(data.length, SHEET_SCHEMA.tabs.length);
  SHEET_SCHEMA.tabs.forEach((tab, i) => assert.deepStrictEqual(data[i].values[0], tab.headers));
  assert.ok(data.some((d) => d.range === "'Apply manually'!A1"));
});

test('Settings rows are schema defaults, overridden by the request, with the folder set and pattern keys appended', () => {
  const data = initialSheetValues(SHEET_SCHEMA, { models, settings: { daily_cap: 5, dry_run: false, template_analyst: 'DOC1' } }, 'FOLDER12345');
  const rows = Object.fromEntries(data.find((d) => d.range === "'Settings'!A1").values.slice(1).map((r) => [r[0], r[1]]));
  assert.strictEqual(rows.daily_cap, '5');
  assert.strictEqual(rows.dry_run, 'FALSE');
  assert.strictEqual(rows.paused, 'TRUE');
  assert.strictEqual(rows.applications_folder, 'FOLDER12345');
  assert.strictEqual(rows.template_analyst, 'DOC1');
  assert.ok(!('template_<variant>' in rows));
});

test('a request value for applications_folder wins over the new folder', () => {
  const data = initialSheetValues(SHEET_SCHEMA, { models, settings: { applications_folder: 'MINE' } }, 'FOLDER12345');
  const row = data.find((d) => d.range === "'Settings'!A1").values.find((r) => r[0] === 'applications_folder');
  assert.strictEqual(row[1], 'MINE');
});

test('Models and Sources rows follow the header order; a bare URL is an active source; no example rows are written', () => {
  const data = initialSheetValues(SHEET_SCHEMA, { models, sources: ['https://example.org/jobs', { url: 'https://example.org/b', active: 'FALSE', note: 'x' }] }, 'F');
  const m = data.find((d) => d.range === "'Models'!A1").values;
  assert.deepStrictEqual(m[2].slice(0, 4), ['writer', 'p', 'm2', '2']);
  const s = data.find((d) => d.range === "'Sources'!A1").values;
  assert.deepStrictEqual(s.slice(1), [['https://example.org/jobs', '', 'TRUE'], ['https://example.org/b', 'x', 'FALSE']]);
  assert.strictEqual(data.find((d) => d.range === "'Applications'!A1").values.length, 1);
});

test('unknown keys are reported, template_<variant> keys are allowed', () => {
  assert.deepStrictEqual(unknownKeys(SHEET_SCHEMA, 'Settings', { daily_cap: 1, dailycap: 2, template_cv_one: 'x', 'template_Bad Name': 'y' }), ['dailycap', 'template_Bad Name']);
  assert.deepStrictEqual(unknownKeys(SHEET_SCHEMA, 'Profile', { scoring_profile: 'x', contact_email: 'y' }), []);
});

test('cellText handles booleans, null and objects, and caps long text', () => {
  assert.strictEqual(cellText('x'.repeat(5000)).length, 2000);
  assert.strictEqual(cellText(true), 'TRUE');
  assert.strictEqual(cellText(null), '');
  assert.strictEqual(cellText([{ a: 1 }]), '[{"a":1}]');
});
