// Shared: turn Settings rows (key, value) into one object. Stop the run (no items) if paused.
const s = {};
for (const it of $input.all()) {
  const k = String(it.json.key || '').trim();
  if (k) s[k] = it.json.value;
}
const truthy = v => String(v).trim().toUpperCase() === 'TRUE';
s.paused = truthy(s.paused);
s.dry_run = truthy(s.dry_run);
for (const k of ['daily_cap', 'fit_floor', 'cost_cap_per_app']) s[k] = Number(s[k]);
if (s.paused) return [];
return [{ json: { settings: s } }];
