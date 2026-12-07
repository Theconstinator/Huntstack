// WHY: Turns a Drive file list into one item per file, so the next HTTP node can move each half-made file of a retried request to the trash.
// UPSTREAM: "Any unfinished ...?" IF (an item with `files`, from a Drive lookup or from "Plan template reuse"). DOWNSTREAM: "Trash unfinished ...".
return $json.files.map(f => ({ json: { id: f.id } }));
