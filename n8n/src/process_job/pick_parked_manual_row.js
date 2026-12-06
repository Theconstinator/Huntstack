// WHY: The parked path writes two tabs; this hands the "Apply manually" row to the Sheets append.
// UPSTREAM: build_parked_rows.js. DOWNSTREAM: "Append parked to Apply manually".
return { json: $('Build parked rows').item.json.manual_row };
