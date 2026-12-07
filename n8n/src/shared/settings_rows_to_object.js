// WHY: Every workflow starts by reading the Settings tab; this turns its key/value rows into one object
//      and stops the run (returns no items) when paused = TRUE.
// UPSTREAM: "Read Settings" Google Sheets node. DOWNSTREAM: the rest of the workflow (reads `settings`).
// @include shared/settings_rows.js
const s = settingsFromRows($input.all());
s.paused = truthy(s.paused);
s.dry_run = dryRunOn(s.dry_run);
s.triage_preview = truthy(s.triage_preview);
s.run_report_email = truthy(s.run_report_email); // Why: missing or empty means FALSE, so the per-run report is opt-in.
for (const k of ['daily_cap', 'run_cap', 'fit_floor', 'cost_cap_per_app']) s[k] = Number(s[k]);
if (s.paused) return [];
return [{ json: { settings: s } }];
