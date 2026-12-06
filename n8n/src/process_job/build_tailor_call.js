// WHY: First step for one job: stop if this job was already drafted or sent (idempotency), otherwise ask the
//      `writer` model for the tailored CV fields and cover letter.
// UPSTREAM: "Start" (job + ctx from the Job Agent loop) and "Look up job in Applications" (rows with this id).
// DOWNSTREAM: "LLM Router (tailor)", then build_critic_call.js.
// @include shared/tailoring_rules.js
const { job, ctx } = $('Start').first().json;
const already = $input.all().some(r => r.json.id === job.id && ['applied', 'drafted'].includes(r.json.status));
if (already) return [{ json: { noop: true, job, ctx, state: { duplicate: true }, cost_so_far: job.cost_so_far } }];
return [{ json: { ...tailorCall(ctx, job, job.cost_so_far, 'tailor'), job, ctx, state: {} } }];
