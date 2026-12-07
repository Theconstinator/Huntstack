// WHY: The tailoring checks (technologies the letter may not invent) and the job scoring (a missing core technology caps the
//      fit) must agree on what counts as a technology and on how a term is matched. Included at build time by `// @include shared/tech_terms.js`.
// UPSTREAM: none (constants and a pure function).
// DOWNSTREAM: shared/tailoring_rules.js (localIssues), job_agent/select_jobs_to_apply.js (adjustedFit).

// Why: technologies the model tends to add to sound like a better match; each one must appear in the fact bank to be used.
const TECH_TERMS = ['Azure', 'AWS', 'GCP', 'Docker', 'Kubernetes', 'Git', 'Linux', 'FastAPI', 'Java', 'C#', '.NET', 'SAP',
  'Power Platform', 'Databricks', 'Spark', 'React', 'TypeScript', 'Terraform', 'MCP'];

// Why: whole-term, case-insensitive match so "Java" does not hit "JavaScript" and "Git" does not hit "digital".
function mentionsTech(text, term) {
  const esc = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`(?<![\\w#])${esc}(?![\\w#])`, 'i').test(text);
}
