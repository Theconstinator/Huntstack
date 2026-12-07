// WHY: Builds the claim response: job data, the CV PDF as base64, the candidate and dry_run. Refuses to hand out a CV whose Google Doc
//      name does not contain the target company (never send one company's CV to another), the same guard as process_job.
// UPSTREAM: "Get CV doc name" (Drive `name`), "Export claimed CV as PDF" (binary `data`, this node's input), "Pick claimable row".
// DOWNSTREAM: "Respond claim". A thrown error goes to "Mark claim failed".
// @include shared/job_identity.js
const { row, candidate, language, dry_run } = $('Pick claimable row').first().json.claim;
const docName = String($('Get CV doc name').first().json.name || '');
const company = companyForFileName(row.company);
if (!company) throw new Error(`Company "${row.company}" gives an empty file-name part`);
if (!docName.includes(company)) throw new Error(`CV doc name "${docName}" does not contain the company "${row.company}"`);
const pdf = await this.helpers.getBinaryDataBuffer(0, 'data');
if (!pdf.length) throw new Error('PDF export returned no file');
return { json: { response: {
  job: { id: row.id, company: row.company, title: row.title, url: row.url, apply_url: row.apply_url, channel: row.platform,
    language, cover_letter: row.cover_letter, cv_file_name: `${docName}.pdf`, cv_pdf_base64: pdf.toString('base64') },
  candidate, dry_run,
} } };
