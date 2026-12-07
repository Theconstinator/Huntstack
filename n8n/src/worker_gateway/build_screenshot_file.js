// WHY: Turns the base64 PNG into a file named <CV file name>_<status>.png (the CV Doc's name, which contains the company).
//      If the Doc name could not be read, the company part of the name is used instead.
// UPSTREAM: "Get CV doc name (result)" (Drive `name`; an `error` item when it failed), "Check result request", "Plan result".
// DOWNSTREAM: "Upload screenshot".
// @include shared/job_identity.js
const req = $('Check result request').first().json;
const row = $('Plan result').first().json.row;
const base = String($json.name || '') || companyForFileName(row.company);
const fileName = `${base}_${req.status}.png`;
const data = await this.helpers.prepareBinaryData(Buffer.from(req.screenshot_b64, 'base64'), fileName, 'image/png');
return { json: { file_name: fileName }, binary: { data } };
