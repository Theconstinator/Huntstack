// WHY: One item per template Doc this request created, so each can be marked finished; this runs only after the Sheet rows pointing at them were written.
// UPSTREAM: "Write template settings" (its input is not used), "Create template Doc" (the created Drive files). DOWNSTREAM: "Mark template Doc done".
return $('Create template Doc').all().map(i => ({ json: { id: i.json.id } }));
