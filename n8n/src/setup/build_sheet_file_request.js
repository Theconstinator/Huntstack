// WHY: Builds the Drive request that creates the empty spreadsheet inside the Huntstack folder, tagged with the request id and
//      not yet done, so a retry can tell a finished Sheet from a half-written one.
// UPSTREAM: "Folder exists?" (a folder already made for this request id, as a Drive file list) or "Create Drive folder" (the new folder),
//           "Check create_sheet request" (request_id).
// DOWNSTREAM: "Create spreadsheet file".
const folderId = $json.files ? $json.files[0].id : $json.id;
const requestId = $('Check create_sheet request').first().json.request_id;
return {
  json: {
    folder_id: folderId,
    create_body: {
      name: 'Huntstack', mimeType: 'application/vnd.google-apps.spreadsheet', parents: [folderId],
      appProperties: { huntstack_req: requestId, huntstack_done: '0', huntstack_folder: folderId },
    },
  },
};
