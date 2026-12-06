// WHY: Builds the application email (cover letter as body, tailored CV attached) as one Gmail API message.
// UPSTREAM: name_pdf_and_check_company.js (json + binary PDF). DOWNSTREAM: "Dry run?" IF -> Gmail draft or send.
// @include shared/gmail_raw_message.js
const d = $json;
const buffer = await this.helpers.getBinaryDataBuffer($itemIndex, 'data');
const subject = d.job.language === 'de' ? `Bewerbung: ${d.job.title}` : `Application: ${d.job.title}`;
const raw = buildRawMessage({ to: d.job.apply_email, subject, text: d.state.final.cover_letter,
  attachment: { name: d.pdf_name, mime: 'application/pdf', buffer } });
return { json: { raw, draft_body: { message: { raw } } } };
