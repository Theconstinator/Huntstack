// WHY: Second write of the parked path: the Applications row with status `parked`.
// UPSTREAM: "Append parked to Apply manually". DOWNSTREAM: "Append parked to Applications".
return { json: $('Build parked rows').item.json.app_row };
