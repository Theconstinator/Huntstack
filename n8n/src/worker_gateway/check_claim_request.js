// WHY: Rejects a claim request without a usable worker_id before any Sheet is read; the id is written into the row's worker_lock.
// UPSTREAM: "Claim" webhook (POST body {worker_id}). DOWNSTREAM: "Claim request valid?" IF.
const id = ($json.body || {}).worker_id;
if (typeof id !== 'string' || !/^[\w.-]{1,40}$/.test(id)) {
  return { json: { ok: false, code: 400, error: 'worker_id must be 1-40 characters: letters, digits, _ . -' } };
}
return { json: { ok: true, worker_id: id } };
