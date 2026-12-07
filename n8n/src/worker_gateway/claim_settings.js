// WHY: Turns the Settings rows into the two flags the gateway needs. Unlike settings_rows_to_object.js it always returns an item
//      when paused = TRUE, so the webhook can answer "no job" instead of never responding.
// UPSTREAM: "Read Settings (claim)". DOWNSTREAM: "Claim paused?" IF.
// @include shared/settings_rows.js
const s = settingsFromRows($input.all());
const paused = truthy(s.paused);
const dryRun = dryRunOn(s.dry_run);
return { json: { settings: { paused, dry_run: dryRun }, reason: paused ? 'paused' : '' } };
