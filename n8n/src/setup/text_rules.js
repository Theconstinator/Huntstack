// WHY: Text clean-up and size limits shared by the setup steps that send CV text to a model and store what it writes back.
// UPSTREAM: none (pure functions). DOWNSTREAM: setup/fact_bank_rules.js, setup/template_rules.js, n8n/tests/setup_text_rules.test.js.

const MAX_CV_CHARS_TOTAL = 60000;

// Why: model text goes into the Sheet and Docs with house style (no em dashes or middle dots), without stray whitespace, and never longer than maxChars.
//      multiline keeps line breaks (a profile text); otherwise the text becomes one line (a fact, a rule).
function cleanText(value, maxChars, multiline) {
  const text = String(value || '').replace(/\s*[—·]\s*/g, ', ');
  return (multiline ? text.replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n') : text.replace(/\s+/g, ' ')).trim().slice(0, maxChars);
}

// Why: bounds the CV text sent to the model; every CV gets an equal share of the total, and the variants that were cut are reported.
function capCvTexts(cvTexts, totalChars) {
  const share = Math.floor((totalChars || MAX_CV_CHARS_TOTAL) / Math.max(1, cvTexts.length));
  const truncated = cvTexts.filter(cv => cv.text.length > share).map(cv => cv.variant);
  return { texts: cvTexts.map(cv => ({ variant: cv.variant, text: cv.text.slice(0, share) })), truncated };
}
