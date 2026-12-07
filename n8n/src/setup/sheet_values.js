// WHY: Pure helpers for reading and writing the Sheet through the Sheets values API: rows as objects, and
//      key/value writes into the Settings and Profile tabs that update an existing key in place or append a new one.
// UPSTREAM: none (pure functions) fed with Sheets API responses (`values`, `valueRanges`).
// DOWNSTREAM: setup/plan_fact_bank_settings.js, setup/plan_template_writes.js, setup/plan_smoke_doc_checks.js,
//             setup/build_template_call.js, setup/build_fact_bank_call.js, n8n/tests/setup_sheet_values.test.js.
// @include shared/model_rows.js
// @include shared/settings_rows.js

// Why: the values API returns a header row then data rows (short rows are trimmed); this makes them objects keyed by header.
function rowsFromValues(values) {
  const [header, ...rows] = values || [];
  return (header ? rows : []).map(r => Object.fromEntries(header.map((h, i) => [h, r[i] === undefined ? '' : r[i]])));
}

// Why: callers pick a model by role name; rows without a provider and model are unusable and left out.
function modelsByRole(values) {
  const usable = rowsFromValues(values).filter(r => r.role && r.provider && r.model);
  return modelsFromRows(usable.map(json => ({ json })));
}

// Why: key/value tabs are read as {key: value}.
const keyValueObject = values => settingsFromRows(rowsFromValues(values).map(json => ({ json })));

// Why: valueRanges come back in request order; this maps them to {tab: values}.
function valuesByTab(tabs, response) {
  const out = {};
  (response.valueRanges || []).forEach((vr, i) => { out[tabs[i]] = vr.values || []; });
  return out;
}

// Why: one values:batchUpdate body for several key/value writes: an existing key has its value cell (column B) rewritten,
//      a new key is appended after the last used row. writes: [{tab, key, value}]; the last write for a key wins.
function planKeyValueWrites(keyColumns, writes) {
  const nextRow = {};
  const rowOf = {};
  const data = [];
  for (const w of writes) {
    const column = keyColumns[w.tab] || [];
    const id = `${w.tab}|${w.key}`;
    if (!(id in rowOf)) {
      const idx = column.findIndex((r, i) => i > 0 && String(r[0] || '').trim() === w.key);
      if (idx >= 0) rowOf[id] = { row: idx + 1, isNew: false };
      else {
        nextRow[w.tab] = nextRow[w.tab] || column.length + 1;
        rowOf[id] = { row: nextRow[w.tab]++, isNew: true };
      }
    }
    const { row, isNew } = rowOf[id];
    const entry = isNew
      ? { range: `'${w.tab}'!A${row}:B${row}`, values: [[w.key, String(w.value)]] }
      : { range: `'${w.tab}'!B${row}`, values: [[String(w.value)]] };
    const prior = data.findIndex(d => d.range === entry.range);
    if (prior >= 0) data[prior] = entry; else data.push(entry);
  }
  return { valueInputOption: 'RAW', data };
}
