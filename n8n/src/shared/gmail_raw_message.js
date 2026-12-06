// WHY: The Gmail API takes one base64url MIME message. Building it ourselves keeps full control: no
//      "sent with n8n" footer, UTF-8 subjects, and the CV attached under the exact file name we checked.
// UPSTREAM: none (pure function). DOWNSTREAM: process_job/build_application_email.js,
//           job_agent/build_run_report.js, error_handler/build_error_alert_email.js,
//           inbox_triage/plan_triage_actions.js, evening_summary/plan_evening_summary.js.

// Why: Gmail's raw field must be base64url without padding.
function toBase64Url(buf) {
  return buf.toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

// Why: one function for plain emails and emails with a single PDF attachment.
function buildRawMessage({ to, subject, text, attachment }) {
  const enc = s => Buffer.from(String(s), 'utf8').toString('base64');
  const wrap = b64 => b64.replace(/(.{76})/g, '$1\r\n');
  const head = [`To: ${to}`, `Subject: =?UTF-8?B?${enc(subject)}?=`, 'MIME-Version: 1.0'];
  let body;
  if (!attachment) {
    body = [...head, 'Content-Type: text/plain; charset=UTF-8', 'Content-Transfer-Encoding: base64', '', wrap(enc(text))];
  } else {
    const b = 'hs_' + Math.random().toString(36).slice(2);
    body = [...head, `Content-Type: multipart/mixed; boundary="${b}"`, '',
      `--${b}`, 'Content-Type: text/plain; charset=UTF-8', 'Content-Transfer-Encoding: base64', '', wrap(enc(text)),
      `--${b}`, `Content-Type: ${attachment.mime}; name="${attachment.name}"`,
      `Content-Disposition: attachment; filename="${attachment.name}"`, 'Content-Transfer-Encoding: base64', '',
      wrap(attachment.buffer.toString('base64')), `--${b}--`];
  }
  return toBase64Url(Buffer.from(body.join('\r\n'), 'utf8'));
}
