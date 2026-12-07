// WHY: A claimed row whose CV could not be exported or failed the company guard must not stay `claimed` and block the queue:
//      it is marked `failed` with the reason in worker_note and the lock cleared.
// UPSTREAM: error output of "Get CV doc name", "Export claimed CV as PDF" or "Build claim response". DOWNSTREAM: "Update failed claim row".
const row = $('Pick claimable row').first().json.claim.row;
const e = $json.error;
const msg = e ? String(e.message || e.description || e) : 'unknown error';
return { json: { id: row.id, status: 'failed', worker_note: `claim failed: ${msg}`.slice(0, 300), worker_lock: '', updated_at: $now.toISO() } };
