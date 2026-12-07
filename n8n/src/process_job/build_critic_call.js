// WHY: Has the `fast` model check the first draft against the posting and the fact bank.
// UPSTREAM: "LLM Router (tailor)". DOWNSTREAM: "LLM Router (critic)", then build_revision_call.js.
// @include shared/tailoring_rules.js
const { job, ctx, llm, cost_so_far } = $json;
const state = { ...$json.state };
if (state.duplicate) return { json: { noop: true, job, ctx, state, cost_so_far } };
if (!llm.ok) { state.stop = `tailoring failed: ${llm.error}`; return { json: { noop: true, job, ctx, state, cost_so_far } }; }
state.draft = trimOverlong(ctx, llm.data);
return { json: { ...criticCall(ctx, job, state.draft, cost_so_far), job, ctx, state } };
