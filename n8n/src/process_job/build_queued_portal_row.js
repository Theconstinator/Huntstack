// WHY: A job whose channel the browser worker can automate (karriere.at form, Personio, rexx ...) is queued in Applications with
//      status `queued_portal`; the worker claims it through the Worker gateway, applies, and reports the final status.
//      The worker needs the apply URL and the Google Doc id of the tailored CV (it exports the PDF itself); the letter is in cover_letter.
// UPSTREAM: "Portal channel?" true branch (job.automatable, set in extract_job_descriptions.js). DOWNSTREAM: "Append queued to Applications".
// @include shared/application_row.js
const d = $('Name PDF and check company').item.json;
return { json: applicationRow(d, 'queued_portal', d.job.channel, { cv_doc_id: d.cv_doc_id, apply_url: d.job.apply_url }) };
