// WHY: The found, upload and copy paths all end here, so the next steps read the CV Doc id from one place.
// UPSTREAM: "CV Doc exists?" (found, a file list), "Upload CV as Doc" or "Copy CV Doc" (Drive file with `id`). DOWNSTREAM: "Export CV text (ingest)", "Respond ingest_cv".
return { json: { doc_id: $json.id || $json.files[0].id } };
