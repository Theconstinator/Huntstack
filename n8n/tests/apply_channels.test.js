// WHY: Guards apply-channel detection: the channel must follow the real apply URL host, not the karriere.at "apply with profile" flag.
// UPSTREAM: src/shared/url_parts.js, src/shared/apply_channels.js (loaded as plain scripts, like the n8n Code node includes them).
// DOWNSTREAM: none. Run: node --test 'n8n/tests/*.test.js'
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const src = ['url_parts.js', 'apply_channels.js'].map((f) => fs.readFileSync(path.join(__dirname, '../src/shared', f), 'utf8')).join('\n');
const { detectApplyChannel } = vm.runInNewContext(src + '\n({ detectApplyChannel })');
const JOB = 'https://www.karriere.at/jobs/123';
const page = (smart, applyUrl) => `<script>{"isSmartApplyJob":${smart}${applyUrl ? `,"applyUrl":"${applyUrl}"` : ''}}</script>`;

test('smart apply + softgarden applyUrl -> softgarden', () => {
  assert.strictEqual(detectApplyChannel(page(true, 'https://acme.softgarden.io/job/1'), JOB).channel, 'softgarden');
});
test('smart apply + bewerben.karriere.at applyUrl -> karriere_at', () => {
  assert.strictEqual(detectApplyChannel(page(true, 'https://bewerben.karriere.at/x/1'), JOB).channel, 'karriere_at');
});
test('smart apply + personio applyUrl -> personio', () => {
  assert.strictEqual(detectApplyChannel(page(true, 'https://acme.jobs.personio.de/job/1'), JOB).channel, 'personio');
});
test('smart apply, no applyUrl -> karriere_at with the posting URL', () => {
  assert.deepStrictEqual({ ...detectApplyChannel(page(true, ''), JOB) }, { channel: 'karriere_at', apply_url: JOB });
});
test('smart apply + company ATS host -> company_form; aplitrak -> unknown', () => {
  assert.strictEqual(detectApplyChannel(page(true, 'https://careers.acme.at/apply/1'), JOB).channel, 'company_form');
  assert.strictEqual(detectApplyChannel(page(true, 'https://acme.aplitrak.com/x'), JOB).channel, 'unknown');
});
