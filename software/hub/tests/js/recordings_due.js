// Runs app.js's own recordingsDueWords, for tests/test_care_words.py: what the banner asks of recordings past the days
// kept (the user, 11/25: asked before they are deleted).
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');
const start = src.search(/^function recordingsDueWords\b/m);
if (start < 0) throw new Error('no recordingsDueWords');
const rest = src.slice(start);
const code = rest.slice(0, rest.search(/^\}\s*$/m) + 1);
const ctx = {result: null};
vm.createContext(ctx);
vm.runInContext(`${code}\nresult = [
  recordingsDueWords({files: 1, bytes: 300 * 1024 ** 2, days: 90}),
  recordingsDueWords({files: 12, bytes: 4.5 * 1024 ** 3, days: 30}),
];`, ctx);
console.log(JSON.stringify(ctx.result));
