// WHY: When any Huntstack workflow crashes, email which workflow, which node and what went wrong.
// UPSTREAM: "Error Trigger" (n8n passes workflow + execution error) and "Read Settings" (error_report_email,
//           notify_email). DOWNSTREAM: "Send error alert" (Gmail API).
// @include shared/gmail_raw_message.js
// @include shared/settings_rows.js
const e = $('Error Trigger').first().json;
const s = settingsFromRows($('Read Settings').all());
const to = s.error_report_email || s.notify_email;
const wf = (e.workflow && e.workflow.name) || 'unknown workflow';
const ex = e.execution || {};
const err = ex.error || {};
const text = [
  `Workflow: ${wf}`,
  `Node: ${ex.lastNodeExecuted || (err.node && err.node.name) || 'unknown'}`,
  `Error: ${err.message || 'no message'}`,
  ex.url ? `Execution: ${ex.url}` : '',
  '', String(err.stack || '').split('\n').slice(0, 8).join('\n'),
].join('\n');
return [{ json: { raw: buildRawMessage({ to, subject: `Huntstack error: ${wf}`, text }) } }];
