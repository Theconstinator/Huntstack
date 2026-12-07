// WHY: A revised version is only trusted after the critic has checked it again.
// UPSTREAM: "LLM Router (revise)". DOWNSTREAM: "LLM Router (recheck)", then decide_final_version.js.
// @include shared/tailoring_rules.js
const { job, ctx, llm, cost_so_far } = $json;
const state = { ...$json.state };
if (!state.mode || state.mode === 'none') return { json: { noop: true, job, ctx, state, cost_so_far } };
if (!llm.ok) { state.revision_error = llm.error; return { json: { noop: true, job, ctx, state, cost_so_far } }; }
state.revised = trimOverlong(ctx, llm.data);
return { json: { ...criticCall(ctx, job, state.revised, cost_so_far), step: 'recheck', job, ctx, state } };
