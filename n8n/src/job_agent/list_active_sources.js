// WHY: One item per active row of the Sources tab, so each results page is fetched once.
// UPSTREAM: load_run_context.js. DOWNSTREAM: "Fetch source pages" HTTP node.
const ctx = $('Load run context').first().json.ctx;
if (!ctx.sources.length) throw new Error('No active rows in the Sources tab');
return ctx.sources.map(s => ({ json: { source_url: s.url } }));
