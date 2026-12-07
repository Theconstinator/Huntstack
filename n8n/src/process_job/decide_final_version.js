// WHY: Picks the version to send, or parks the job with a reason. A fix that still fails, or any cost-cap
//      stop, parks the job; a keyword pass that fails its recheck falls back to the passing first draft.
// UPSTREAM: "LLM Router (recheck)". DOWNSTREAM: "Ready to render?" IF: render and apply, or record as parked.
// @include shared/tailoring_rules.js
// @include shared/job_identity.js
const { job, ctx, llm, cost_so_far } = $json;
const state = { ...$json.state };
let final = null, reason = '';
// Why: the recheck passes only if the critic ran and both the critic and the format checks are clean.
const recheckPasses = () => llm.ok && !criticBlocks(llm.data).length && !localIssues(ctx, state.revised, job).length;
if (state.stop) reason = state.stop;
else if (state.mode === 'none') final = state.draft;
else if (state.mode === 'fix') {
  if (state.revision_error) reason = `revision failed: ${state.revision_error}`;
  else if (recheckPasses()) final = state.revised;
  else reason = 'failed quality check: ' + [...(llm.ok ? criticBlocks(llm.data) : ['recheck did not run']), ...localIssues(ctx, state.revised, job)].join('; ').slice(0, 300);
} else if (state.mode === 'keywords') {
  final = (!state.revision_error && recheckPasses()) ? state.revised : state.draft;
}
if (/cost cap/.test(reason)) reason = 'cost cap reached';
const fileName = `${String(ctx.settings.candidate_name || 'CV').replace(/\s+/g, '_')}_CV_${companyForFileName(job.company)}`;
return { json: { job, ctx, state: { ...state, final }, ready: !!final, reason, file_name: fileName,
  template_id: ctx.settings['template_' + job.best_cv], cost_so_far } };
