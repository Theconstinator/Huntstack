// WHY: Turns the Settings rows into the two flags the gateway needs. Unlike settings_rows_to_object.js it always returns an item
//      when paused = TRUE, so the webhook can answer "no job" instead of never responding.
// UPSTREAM: "Read Settings (claim)". DOWNSTREAM: "Claim paused?" IF.
// @include shared/settings_rows.js
const s = settingsFromRows($input.all());
const paused = truthy(s.paused);
// Why: dry_run is read as "anything but FALSE is a dry run", so a missing or misspelled value never submits.
const dryRun = String(s.dry_run).trim().toUpperCase() !== 'FALSE';
return { json: { settings: { paused, dry_run: dryRun }, reason: paused ? 'paused' : '' } };
