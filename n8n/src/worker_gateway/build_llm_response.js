// WHY: Reduces the LLM Router result to the three fields the worker needs.
// UPSTREAM: "LLM Router (gateway)" (item with `llm`). DOWNSTREAM: "Respond llm".
const llm = $json.llm || {};
return { json: { response: { ok: !!llm.ok, data: llm.ok ? llm.data : null, error: llm.ok ? '' : String(llm.error || 'no result') } } };
