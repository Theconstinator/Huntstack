// WHY: Decides whether the draft needs one more `writer` pass: a fix if the critic or the format checks found
//      a blocking problem, or a keyword pass if coverage is under 70. Otherwise skips the call.
// UPSTREAM: "LLM Router (critic)". DOWNSTREAM: "LLM Router (revise)", then build_recheck_call.js.
// @include shared/tailoring_rules.js
const { job, ctx, llm, cost_so_far } = $json;
const state = { ...$json.state };
// Why: passes the item through unchanged so the revise call is a no-op.
const skip = () => ({ json: { noop: true, job, ctx, state, cost_so_far } });
if (state.duplicate || state.stop) return skip();
if (!llm.ok) { state.stop = `quality check failed to run: ${llm.error}`; return skip(); }
state.critic = llm.data;
const blocks = [...criticBlocks(state.critic), ...localIssues(ctx, state.draft, job)];
const previous = 'PREVIOUS VERSION:\n' + JSON.stringify(state.draft);
if (blocks.length) {
  state.mode = 'fix';
  const findings = 'REVIEW FINDINGS. Fix every one of these and change nothing else:\n- ' + blocks.join('\n- ');
  return { json: { ...tailorCall(ctx, job, cost_so_far, 'revise (fix)', findings + '\n\n' + previous), job, ctx, state } };
}
const missing = state.critic.missing_supported_keywords || [];
if (Number(state.critic.keyword_coverage) < 70 && missing.length) {
  state.mode = 'keywords';
  const ask = 'Work these posting keywords in where the supporting facts already appear. Change nothing else:\n' + missing.join(', ');
  return { json: { ...tailorCall(ctx, job, cost_so_far, 'revise (keywords)', ask + '\n\n' + previous), job, ctx, state } };
}
state.mode = 'none';
return skip();
