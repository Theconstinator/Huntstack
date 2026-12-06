// WHY: The Sheets append replaces the item with the written row; this brings back the call result.
// UPSTREAM: "Append to Log". DOWNSTREAM: "Retry?" (one retry on invalid JSON) or return_result_to_caller.js.
return { json: $('Normalize').item.json };
