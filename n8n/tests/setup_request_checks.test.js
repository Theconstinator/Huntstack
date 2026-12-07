// WHY: Guards request validation for the setup webhooks: CV lists, whose variants become Settings keys.
// UPSTREAM: n8n/src/setup/request_checks.js. DOWNSTREAM: none. Run: node --test n8n/tests/setup_request_checks.test.js
const test = require('node:test');
const assert = require('node:assert');
const { loadSetup } = require('./load_setup_helpers');

const { cvListProblem, rejectRequest, requestIdProblem } = loadSetup(['setup/request_checks.js'], ['cvListProblem', 'rejectRequest', 'requestIdProblem']);

test('a valid CV list has no problem', () => {
  assert.strictEqual(cvListProblem([{ variant: 'analyst', doc_id: '1AbCdEfGhIjK' }, { variant: 'pm_2', doc_id: '1AbCdEfGhIjL' }]), '');
});

test('empty list, bad variant names, missing doc ids and duplicates are rejected', () => {
  assert.ok(cvListProblem([]));
  assert.ok(cvListProblem(undefined));
  assert.ok(cvListProblem([{ variant: 'Bad Name', doc_id: '1AbCdEfGhIjK' }]));
  assert.ok(cvListProblem([{ variant: 'a', doc_id: 'x' }]));
  assert.match(cvListProblem([{ variant: 'owner', doc_id: '1AbCdEfGhIjK' }]), /reserved/);
  assert.match(cvListProblem([{ variant: 'a', doc_id: '1AbCdEfGhIjK' }, { variant: 'a', doc_id: '1AbCdEfGhIjL' }]), /twice/);
});

test('rejectRequest answers 400 with the reason', () => {
  assert.deepStrictEqual(rejectRequest('no'), { json: { ok: false, code: 400, error: 'no' } });
});

test('request ids are 16-64 characters of letters, digits, _ and -', () => {
  assert.strictEqual(requestIdProblem('abcd1234-efgh_5678'), '');
  for (const bad of [undefined, 'short', 'x'.repeat(65), "abcd1234efgh5678'; drop", 'abcd 1234 efgh 5678']) assert.ok(requestIdProblem(bad), String(bad));
});
