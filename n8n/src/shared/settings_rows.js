// WHY: The Settings tab is key/value rows; several workflows need it as one object.
// UPSTREAM: none (pure function) fed with the items of a "Read Settings" Google Sheets node.
// DOWNSTREAM: shared/settings_rows_to_object.js, worker_gateway/claim_settings.js, error_handler/build_error_alert_email.js,
//             shared/triage_terms.js, job_agent/normalize_and_filter_jobs.js (settingList).

// Why: turns Sheet rows [{key, value}] into {key: value}, skipping rows without a key.
function settingsFromRows(items) {
  const s = {};
  for (const it of items) {
    const k = String(it.json.key || '').trim();
    if (k) s[k] = it.json.value;
  }
  return s;
}

// Why: splits a comma-separated Settings value into trimmed lowercase entries.
const settingList = v => String(v || '').split(',').map(x => x.trim().toLowerCase()).filter(Boolean);

// Why: Sheet cells hold booleans as the text TRUE/FALSE.
const truthy = v => String(v).trim().toUpperCase() === 'TRUE';

// Why: dry_run is "anything but FALSE is a dry run", so a missing or misspelled value never sends or submits.
const dryRunOn = v => String(v).trim().toUpperCase() !== 'FALSE';
