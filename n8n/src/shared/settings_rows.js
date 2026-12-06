// WHY: The Settings tab is key/value rows; several workflows need it as one object.
// UPSTREAM: none (pure function) fed with the items of a "Read Settings" Google Sheets node.
// DOWNSTREAM: shared/settings_rows_to_object.js, error_handler/build_error_alert_email.js.

// Why: turns Sheet rows [{key, value}] into {key: value}, skipping rows without a key.
function settingsFromRows(items) {
  const s = {};
  for (const it of items) {
    const k = String(it.json.key || '').trim();
    if (k) s[k] = it.json.value;
  }
  return s;
}
