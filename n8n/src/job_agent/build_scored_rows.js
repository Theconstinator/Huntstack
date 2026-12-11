// WHY: Turns the scored_rows of the selection result into one item per row, so a single Sheets append writes them all.
// UPSTREAM: select_jobs_to_apply.js (item 0 carries `scored_rows`). DOWNSTREAM: "Append to Scored" (no items = no write).
return ($json.scored_rows || []).map(row => ({ json: row }));
