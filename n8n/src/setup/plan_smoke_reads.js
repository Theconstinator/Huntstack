// WHY: Finds which schema tabs exist, then builds one values:batchGet URL that reads the header row of each tab and the whole
//      Settings, Profile and Models tabs (asking for a missing tab would fail the whole read).
// UPSTREAM: "Read tab titles" (spreadsheet tab titles, or an `error` item), "Check smoke request" (sheet_id).
// DOWNSTREAM: "Read smoke tabs".
// @include setup/sheet_layout.js
const FULL_TABS = ['Settings', 'Profile', 'Models'];
const titles = ($json.sheets || []).map(s => s.properties.title);
const existing = SHEET_SCHEMA.tabs.map(t => t.name).filter(name => titles.includes(name));
const ranges = existing.map(name => (FULL_TABS.includes(name) ? name : `'${name}'!1:1`));
const sheetId = $('Check smoke request').first().json.sheet_id;
return {
  json: {
    existing,
    read_url: `https://sheets.googleapis.com/v4/spreadsheets/${sheetId}/values:batchGet?` + ranges.map(r => 'ranges=' + encodeURIComponent(r)).join('&'),
  },
};
