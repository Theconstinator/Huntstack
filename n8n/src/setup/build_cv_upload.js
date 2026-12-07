// WHY: Drive's multipart upload converts the file to a Google Doc when the metadata asks for that type; the file body is
//      sent as base64 inside the multipart text, because Code nodes here have no binary helpers for raw bodies.
// UPSTREAM: "Check ingest_cv request" via "Upload or copy?" (upload branch). DOWNSTREAM: "Upload CV as Doc".
const req = $('Check ingest_cv request').first().json;
const BOUNDARY = 'huntstack_cv_upload_boundary';
const metadata = { name: req.doc_name, mimeType: 'application/vnd.google-apps.document', appProperties: { huntstack_req: req.request_id } };
if (req.folder_id) metadata.parents = [req.folder_id];
const body = [
  `--${BOUNDARY}`, 'Content-Type: application/json; charset=UTF-8', '', JSON.stringify(metadata),
  `--${BOUNDARY}`, `Content-Type: ${req.mime}`, 'Content-Transfer-Encoding: base64', '', req.data_base64,
  `--${BOUNDARY}--`, '',
].join('\r\n');
return { json: { multipart_body: body, content_type: `multipart/related; boundary=${BOUNDARY}` } };
