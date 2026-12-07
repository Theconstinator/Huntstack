// WHY: A retried request whose templates were all finished earlier is answered from them, without a model call; anything less than
//      all finished means the partial ones are trashed and the work starts again.
// UPSTREAM: "Find template by request" (one Drive file list per variant, same order as "Template lookup items").
// DOWNSTREAM: "Templates complete?" IF; `files` (every file found) goes to "Any unfinished templates?".
const variants = $('Template lookup items').all().map(i => i.json.variant);
const lists = $input.all().map(i => i.json.files || []);
const finished = lists.map(files => files.find(f => f.appProperties.huntstack_done === '1'));
const allDone = finished.every(Boolean);
return {
  json: {
    all_done: allDone,
    existing: allDone ? variants.map((variant, i) => ({ variant, template_doc: finished[i].id, reused: true })) : [],
    files: allDone ? [] : lists.flat().map(f => ({ id: f.id })),
  },
};
