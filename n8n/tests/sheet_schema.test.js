// WHY: Keeps n8n/sheet_schema.json (the Google Sheet layout the setup wizard creates) in step with the code that reads and writes the Sheet.
// UPSTREAM: n8n/sheet_schema.json, n8n/build.py (tab names), n8n/src/**/*.js (Settings and Profile keys read by Code nodes).
// DOWNSTREAM: none. Run: node --test n8n/tests/*.test.js
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');

const N8N = path.join(__dirname, '..');
const schema = JSON.parse(fs.readFileSync(path.join(N8N, 'sheet_schema.json'), 'utf8'));
const tab = (name) => schema.tabs.find((t) => t.name === name);

// Why: every file under a directory, so the key scan covers all Code node sources.
const filesUnder = (dir) => fs.readdirSync(dir, { withFileTypes: true })
  .flatMap((e) => (e.isDirectory() ? filesUnder(path.join(dir, e.name)) : [path.join(dir, e.name)]));

// Why: the Settings and Profile keys the code reads, found by the access patterns the Code nodes use.
function keysReadInCode() {
  const found = { Settings: new Set(), Profile: new Set() };
  const files = [...filesUnder(path.join(N8N, 'src')).filter((f) => f.endsWith('.js')), path.join(N8N, 'build.py')];
  for (const f of files) {
    const text = fs.readFileSync(f, 'utf8');
    const add = (re, which) => { for (const m of text.matchAll(re)) found[which].add(m[1]); };
    add(/\b(?:ctx\.)?settings\.([a-z_]+)\b/g, 'Settings');
    add(/\bsettingsFromRows\(.*?\)\)\.([a-z_]+)\b/g, 'Settings');
    add(/\b(?:ctx\.)?profile\.([a-z_]+)\b/g, 'Profile');
    add(/['"`](contact_[a-z_]+)['"`]?\s*:/g, 'Profile');
    add(/\b(contact_[a-z_]+)\b(?=')/g, 'Profile');
    if (/const s = (?:\$\('Settings object'\)|ctx\.settings)/.test(text)) add(/\bs\.([a-z_]+)\b/g, 'Settings');
  }
  return found;
}

test('every Settings and Profile key read in the code is in the schema', () => {
  const found = keysReadInCode();
  for (const which of ['Settings', 'Profile']) {
    const known = new Set(tab(which).keys.map((k) => k.key));
    const missing = [...found[which]].filter((k) => !known.has(k));
    assert.deepStrictEqual(missing, [], `${which} keys read in code but missing from sheet_schema.json`);
  }
});

test('every tab name used in build.py is in the schema', () => {
  const py = fs.readFileSync(path.join(N8N, 'build.py'), 'utf8');
  const used = new Set();
  for (const m of py.matchAll(/sheet_(?:read|write)\("[^"]+",\s*"([^"]+)"/g)) used.add(m[1]);
  for (const m of py.matchAll(/for tab in \[([^\]]+)\]/g)) for (const t of m[1].matchAll(/"([^"]+)"/g)) used.add(t[1]);
  assert.ok(used.size >= 10, `expected to find the tab names in build.py, found ${[...used]}`);
  const missing = [...used].filter((t) => !tab(t));
  assert.deepStrictEqual(missing, [], 'tabs used in build.py but missing from sheet_schema.json');
});

test('schema is well formed: unique tabs, headers without duplicates, example rows match headers', () => {
  const names = schema.tabs.map((t) => t.name);
  assert.strictEqual(new Set(names).size, names.length);
  for (const t of schema.tabs) {
    assert.strictEqual(new Set(t.headers).size, t.headers.length, `${t.name} has duplicate headers`);
    for (const row of t.example_rows || []) {
      assert.deepStrictEqual(Object.keys(row).sort(), [...t.headers].sort(), `${t.name} example row keys differ from headers`);
    }
    for (const k of t.keys || []) assert.ok(k.key && 'default' in k && 'required' in k && 'asked_in_setup' in k && k.description, `${t.name}.${k.key} incomplete`);
  }
});
