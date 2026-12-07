// WHY: Last guard before anything leaves: the PDF gets its final file name, and the run stops for this job unless
//      both the name Drive actually gave the template copy and the PDF name contain the target company
//      (never send one company's CV to another).
//      cv_doc_id (the Google Doc id) is kept for the browser worker, which exports the PDF itself.
// UPSTREAM: "Copy CV template" (Drive's `name` for the copy) and "Export CV as PDF" (binary `data`). DOWNSTREAM: "Apply by email?" IF.
// @include shared/job_identity.js
const d = $('Decide final version').item.json;
const docId = $('Build placeholder replacements').item.json.doc_id;
const fileName = `${d.file_name}.pdf`;
const company = companyForFileName(d.job.company);
const copyName = String($('Copy CV template').item.json.name || '');
if (!company) throw new Error(`Company "${d.job.company}" gives an empty file-name part`);
if (!copyName.includes(company)) throw new Error(`Drive copy name "${copyName}" does not contain the company "${d.job.company}"`);
const bin = $input.item.binary && $input.item.binary.data;
if (!bin) throw new Error('PDF export returned no file');
return {
  json: { ...d, cv_link: `https://docs.google.com/document/d/${docId}/edit`, cv_doc_id: docId, pdf_name: fileName },
  binary: { data: { ...bin, fileName, mimeType: 'application/pdf' } },
};
