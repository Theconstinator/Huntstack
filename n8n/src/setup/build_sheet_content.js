// WHY: Builds what turns the empty spreadsheet into the Huntstack Sheet: the tabs (first tab renamed, others added), one values:batchUpdate
//      with every header row and the Settings, Profile, Models and Sources rows (schema defaults overridden by the request,
//      applications_folder set to the new folder), the "done" tag put on last, and the answer to the wizard.
// UPSTREAM: "Create spreadsheet file" (`id`), "Build sheet file request" (folder_id), "Check create_sheet request" (req).
// DOWNSTREAM: "Add sheet tabs", "Write sheet values", "Mark sheet done", "Respond create_sheet" (reads `response`).
// @include setup/sheet_layout.js
const folderId = $('Build sheet file request').first().json.folder_id;
const req = $('Check create_sheet request').first().json.req;
return {
  json: {
    sheet_id: $json.id,
    tabs_body: { requests: tabSetupRequests(SHEET_SCHEMA) },
    values_body: { valueInputOption: 'RAW', data: initialSheetValues(SHEET_SCHEMA, req, folderId) },
    done_body: { appProperties: { huntstack_done: '1' } },
    response: { ok: true, sheet_id: $json.id, folder_id: folderId },
  },
};
