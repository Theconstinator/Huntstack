// WHY: Checks the Scored-tab memory: which ids count as recently scored (so they are dropped before scoring) and the rows appended afterwards.
// UPSTREAM: n8n/src/shared/scored_jobs.js. DOWNSTREAM: none. Run: node --test n8n/tests/*.test.js
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');

const source = fs.readFileSync(path.join(__dirname, '..', 'src', 'shared', 'scored_jobs.js'), 'utf8');
const { recentlyScoredIds, scoredRow } = new Function(`${source}\nreturn { recentlyScoredIds, scoredRow };`)();

const TODAY = '2026-12-11';
const rows = [
  { id: 'a|x|wien', scored_at: '2026-12-10' },
  { id: 'b|x|wien', scored_at: '2026-11-11' }, // 30 days ago: outside a 30-day window
  { id: 'c|x|wien', scored_at: '2026-11-12' }, // 29 days ago: inside
];

test('jobs scored within the window are returned, older ones are scored again', () => {
  assert.deepStrictEqual(recentlyScoredIds(rows, TODAY, '30'), ['a|x|wien', 'c|x|wien']);
  assert.deepStrictEqual(recentlyScoredIds(rows, TODAY, 5), ['a|x|wien']);
});

test('blank or invalid window falls back to 30 days, 0 disables the memory', () => {
  assert.deepStrictEqual(recentlyScoredIds(rows, TODAY, ''), ['a|x|wien', 'c|x|wien']);
  assert.deepStrictEqual(recentlyScoredIds(rows, TODAY, undefined), ['a|x|wien', 'c|x|wien']);
  assert.deepStrictEqual(recentlyScoredIds(rows, TODAY, 'abc'), ['a|x|wien', 'c|x|wien']);
  assert.deepStrictEqual(recentlyScoredIds(rows, TODAY, 0), []);
});

test('missing or broken data is safe: no rows, no id, no or unreadable date', () => {
  assert.deepStrictEqual(recentlyScoredIds(undefined, TODAY, 30), []);
  assert.deepStrictEqual(recentlyScoredIds([], TODAY, 30), []);
  assert.deepStrictEqual(recentlyScoredIds([{ error: 'Sheet not found' }, { id: 'd', scored_at: '' }, { id: 'e', scored_at: 'n/a' }, { scored_at: TODAY }], TODAY, 30), []);
});

test('append rows carry exactly the sheet headers; expired jobs get an empty fit', () => {
  const schema = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'sheet_schema.json'), 'utf8'));
  const headers = schema.tabs.find((t) => t.name === 'Scored').headers;
  const job = { id: 'a|x|wien', title: 'T', company: 'A', url: 'https://example.com/1', description: 'ignored' };
  assert.deepStrictEqual(scoredRow(job, 42, TODAY), { id: 'a|x|wien', scored_at: TODAY, fit: 42, title: 'T', company: 'A', url: 'https://example.com/1' });
  assert.deepStrictEqual(Object.keys(scoredRow(job, 42, TODAY)), headers);
  assert.strictEqual(scoredRow(job, undefined, TODAY).fit, '');
  assert.strictEqual(scoredRow(job, 0, TODAY).fit, 0);
});

// Why: runs the real "Normalize and filter jobs" Code node body with the given context and parsed jobs.
const withIncludes = (f) => fs.readFileSync(path.join(__dirname, '..', 'src', f), 'utf8')
  .replace(/^\/\/ @include (\S+)\s*$/gm, (_, inc) => withIncludes(inc));
function runFilter(ctx, jobs) {
  const nodes = { 'Load run context': { json: { ctx } }, 'Parse job listings': { json: { parsed_jobs: jobs } } };
  const $ = (name) => ({ first: () => nodes[name] });
  return new Function('$', '$input', withIncludes('job_agent/normalize_and_filter_jobs.js'))($, { all: () => [] });
}
const baseCtx = { settings: {}, known_ids: [], scored_ids: [], reapply: {} };
const job = { company: 'A', title: 'T', city: 'Wien', url: 'https://example.com/1' };

test('filter drops a scored job and counts it as already_scored', () => {
  const out = runFilter({ ...baseCtx, scored_ids: ['a|t|wien'] }, [job]);
  assert.strictEqual(out[0].json.noop, true);
  assert.strictEqual(out[0].json.stats.dropped.already_scored, 1);
});

test('filter keeps a job that was not scored recently, or when scored_ids is missing', () => {
  assert.strictEqual(runFilter(baseCtx, [job])[0].json.job.id, 'a|t|wien');
  assert.strictEqual(runFilter({ ...baseCtx, scored_ids: undefined }, [job])[0].json.job.id, 'a|t|wien');
});

test('a re-application candidate is dropped when its new id was scored, kept when only the old id was', () => {
  const reapply = { 'a|t|wien': 'a|t|wien~r2' };
  assert.strictEqual(runFilter({ ...baseCtx, reapply, scored_ids: ['a|t|wien~r2'] }, [job])[0].json.noop, true);
  assert.strictEqual(runFilter({ ...baseCtx, reapply, scored_ids: ['a|t|wien'] }, [job])[0].json.job.id, 'a|t|wien~r2');
});
