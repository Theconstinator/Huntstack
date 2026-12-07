// WHY: Turns n8n/sheet_schema.json into the Google Sheet the setup wizard creates: the tabs, their header rows and the
//      Settings, Profile, Models and Sources rows, so the layout is defined once and never retyped.
// UPSTREAM: n8n/sheet_schema.json (inlined at build time by workflow_building_blocks.py, replacing the token on the const line below).
// DOWNSTREAM: setup/check_create_sheet_request.js, setup/build_sheet_content.js, setup/plan_smoke_reads.js, setup/plan_smoke_doc_checks.js,
//             n8n/tests/setup_sheet_layout.test.js.
const SHEET_SCHEMA = __SHEET_SCHEMA__;

const MAX_CELL_CHARS = 2000;

// Why: Sheet cells hold booleans as the text TRUE/FALSE and everything else as text (objects as JSON), and a request cannot fill a cell with more than MAX_CELL_CHARS.
function cellText(v) {
  if (v === undefined || v === null) return '';
  if (typeof v === 'boolean') return v ? 'TRUE' : 'FALSE';
  return (typeof v === 'object' ? JSON.stringify(v) : String(v)).slice(0, MAX_CELL_CHARS);
}

// Why: the spreadsheets.batchUpdate requests that turn a new spreadsheet (one tab, "Sheet1", id 0) into the schema's tabs, in schema order,
//      each with a frozen header row: the first tab is renamed, the others are added.
function tabSetupRequests(schema) {
  return schema.tabs.map((tab, i) => (i === 0
    ? { updateSheetProperties: { properties: { sheetId: 0, title: tab.name, gridProperties: { frozenRowCount: 1 } }, fields: 'title,gridProperties.frozenRowCount' } }
    : { addSheet: { properties: { title: tab.name, gridProperties: { frozenRowCount: 1 } } } }));
}

// Why: a schema key is either a plain name or a pattern such as template_<variant>; this tells whether a requested key is allowed.
function isKnownKey(tab, key) {
  return (tab.keys || []).some(k => (k.pattern
    ? new RegExp('^' + k.key.replace('<variant>', '[a-z0-9_]+') + '$').test(key)
    : k.key === key));
}

// Why: keys in a request that the schema does not know are typos; the check node rejects them by name.
function unknownKeys(schema, tabName, given) {
  const tab = schema.tabs.find(t => t.name === tabName);
  return Object.keys(given || {}).filter(k => !isKnownKey(tab, k));
}

// Why: one row per schema key (default, overridden by the request), then the requested pattern keys such as template_<variant>.
function keyValueRows(tab, given) {
  const g = given || {};
  const withNote = tab.headers.includes('note');
  const fixed = tab.keys.filter(k => !k.pattern);
  const rows = fixed.map(k => [k.key, k.key in g ? cellText(g[k.key]) : k.default, ...(withNote ? [k.description] : [])]);
  const known = new Set(fixed.map(k => k.key));
  for (const [key, value] of Object.entries(g)) if (!known.has(key)) rows.push([key, cellText(value), ...(withNote ? [''] : [])]);
  return rows;
}

// Why: Models and Sources rows are objects keyed by header; a bare URL string is a source that is active.
function tableRows(tab, items) {
  return (items || []).map(item => {
    const o = typeof item === 'string' ? { url: item, active: 'TRUE' } : item;
    return tab.headers.map(h => cellText(o[h]));
  });
}

// Why: the values:batchUpdate data for a fresh sheet: header row for every tab, plus the rows setup knows.
//      folderId becomes Settings applications_folder unless the request set it.
function initialSheetValues(schema, req, folderId) {
  const settings = { applications_folder: folderId, ...(req.settings || {}) };
  return schema.tabs.map(tab => {
    let rows = [];
    if (tab.name === 'Settings') rows = keyValueRows(tab, settings);
    else if (tab.name === 'Profile') rows = keyValueRows(tab, req.profile);
    else if (tab.name === 'Models') rows = tableRows(tab, req.models);
    else if (tab.name === 'Sources') rows = tableRows(tab, req.sources);
    return { range: `'${tab.name}'!A1`, values: [tab.headers, ...rows] };
  });
}
