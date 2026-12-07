// WHY: One definition of "the same job" and "the same company", so dedupe, exclusions, the Companies tab and
//      CV file names all agree. Included at build time by `// @include shared/job_identity.js`.
// UPSTREAM: none (pure functions). DOWNSTREAM: job_agent/{load_run_context,extract_job_descriptions,normalize_and_filter_jobs}.js,
//           inbox_triage/plan_triage_actions.js, process_job/{decide_final_version,
//           name_pdf_and_check_company,build_company_row}.js, shared/application_row.js.

// Why: company names arrive as "Foo GmbH", "FOO AG", "Foo & Co. KG"; all must map to one key.
function normCompany(name) {
  return String(name || '').toLowerCase()
    .replace(/\b(?:gesellschaft|ges)\.?\s*m\.?\s*b\.?\s*h\.?/g, ' ')
    .replace(/\b(gesmbh|gmbh|ag|kg|og|se|e\.?u\.?|inc|ltd|llc|sa|s\.a\.|bv|nv|plc|co|& co|und co)\b\.?/g, ' ')
    .replace(/[^a-z0-9äöüß ]+/g, ' ').replace(/\s+/g, ' ').trim();
}

// Why: titles carry gender tags like (m/w/d) or (f/m/x) that differ between reposts of the same job.
function normTitle(title) {
  return String(title || '').toLowerCase()
    .replace(/\(\s*[mwfdx*](?:\s*[\/|,]\s*[mwfdx*]){1,3}\s*\*?\s*\)|\((?:all genders?|alle geschlechter|divers)\)/g, ' ')
    .replace(/\b[mwfdx](?:\s*[\/|,]\s*[mwfdx]){1,3}\s*$/, ' ')
    .replace(/[^a-z0-9äöüß ]+/g, ' ').replace(/\s+/g, ' ').trim();
}

// Why: "Wien 1. Bezirk (Innere Stadt)" and "Wien" are the same place for dedupe.
function normCity(city) {
  return String(city || '').toLowerCase().replace(/^\s*\d{4,5}\s+/, '').split(/[\d(,]/)[0].trim();
}

// Why: stable id = company|title|city, used to apply once per posting across runs.
function jobId(job) {
  return [normCompany(job.company), normTitle(job.title), normCity(job.city)].join('|');
}

// Why: the CV file name must contain the target company, in a form safe for Drive and email attachments.
function companyForFileName(name) {
  return String(name || '').normalize('NFKD').replace(/[̀-ͯ]/g, '')
    .replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 60);
}
