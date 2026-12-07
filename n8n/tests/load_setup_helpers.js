// WHY: Loads the setup Code-node helper files the way n8n runs them (plain scripts sharing one scope), with the build-time tokens filled in, so tests call the real code.
// UPSTREAM: n8n/src/setup/*.js, n8n/sheet_schema.json. DOWNSTREAM: tests/setup_*.test.js.
const fs = require('fs');
const path = require('path');

const N8N = path.join(__dirname, '..');

// Why: a src file with its `// @include` lines replaced by the included files, as the build does.
const withIncludes = (f) => fs.readFileSync(path.join(N8N, 'src', f), 'utf8')
  .replace(/^\/\/ @include (\S+)\s*$/gm, (_, inc) => withIncludes(inc));

// Why: returns the named top-level functions and constants of the given src/setup files (run with `new Function`, where `$json` and friends do not exist, so only pure helpers load).
function loadSetup(files, names) {
  const schema = fs.readFileSync(path.join(N8N, 'sheet_schema.json'), 'utf8');
  const source = files.map(withIncludes).join('\n')
    .replace(/__SHEET_SCHEMA__/g, schema)
    .replace(/__PROMPT_SETUP_FACTS__/g, JSON.stringify('FACTS PROMPT'))
    .replace(/__PROMPT_SETUP_PLACEHOLDERS__/g, JSON.stringify('PLACEHOLDERS PROMPT'));
  return new Function(`${source}\nreturn { ${names.join(', ')} };`)(); // same realm as the test, so deepStrictEqual works
}

module.exports = { loadSetup };
