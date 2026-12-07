// WHY: Records a drafted or sent application in the Applications tab (one status column for later tools).
// UPSTREAM: "Create Gmail draft" or "Send application email". DOWNSTREAM: "Append to Applications".
// @include shared/application_row.js
const d = $('Name PDF and check company').item.json;
return { json: applicationRow(d, d.ctx.settings.dry_run ? 'drafted' : 'applied', 'email') };
