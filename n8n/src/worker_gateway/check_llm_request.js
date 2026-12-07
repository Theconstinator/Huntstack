// WHY: Validates an LLM request from the worker: the `fast` role only, bounded prompts and token count, and a schema object (or none).
// UPSTREAM: "LLM request" webhook (POST body {role, system, user, schema, max_tokens}). DOWNSTREAM: "LLM request valid?" IF.
const b = $json.body || {};
const bad = error => ({ json: { ok: false, code: 400, error } });
if (b.role !== 'fast') return bad('role must be "fast"');
if (typeof b.system !== 'string' || typeof b.user !== 'string' || !b.user.trim()) return bad('system and user must be strings, user not empty');
if (b.system.length + b.user.length > 60000) return bad('system and user together may not exceed 60000 characters');
const schema = b.schema === undefined ? null : b.schema;
if (schema !== null && (typeof schema !== 'object' || Array.isArray(schema))) return bad('schema must be a JSON schema object or null');
const maxTokens = b.max_tokens === undefined ? 1000 : Number(b.max_tokens);
if (!Number.isInteger(maxTokens) || maxTokens < 1 || maxTokens > 4000) return bad('max_tokens must be an integer from 1 to 4000');
return { json: { ok: true, role: b.role, system: b.system, user: b.user, schema, max_tokens: maxTokens } };
