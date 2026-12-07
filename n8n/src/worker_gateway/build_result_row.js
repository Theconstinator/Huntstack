// WHY: The Applications update for a result: new status, worker_note (the worker's note plus the screenshot link when one was uploaded),
//      updated_at, and the worker_lock cleared. The Sheet node ignores item fields that are not columns.
// UPSTREAM: "Check result request", "Plan result", "Upload screenshot" (only when a screenshot was sent; an `error` item when the upload failed,
//           and the upload node is read only when the plan says a screenshot was sent, because a node that did not run cannot be read).
// DOWNSTREAM: "Update result row".
const req = $('Check result request').first().json;
let note = req.note;
if (($('Plan result').first().json).has_screenshot) {
  const up = $('Upload screenshot').first().json;
  note = `${note} | ${up.id ? `screenshot: https://drive.google.com/file/d/${up.id}/view` : 'screenshot upload failed'}`.replace(/^ \| /, '');
}
return { json: { id: req.id, status: req.status, worker_note: note, updated_at: $now.toISO(), worker_lock: '' } };
