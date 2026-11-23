// Runs app.js's own nightWords on night summaries, for tests/test_care_words.py (Codex's review 24A, B-094).
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');

function take(name) {
  const start = src.search(new RegExp(`^function ${name}\\b`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  const rest = src.slice(start);
  const end = rest.search(/^\}[;]?\s*$/m);
  return rest.slice(0, end + rest.slice(end).indexOf('\n'));
}

const ctx = {Math, out: null};
vm.createContext(ctx);
vm.runInContext(`${take('span')}\n${take('nightWords')}
const base = {up: 0, bathroom: 0, longest_min: 0, bed_at: '22:00', in_bed_min: 35};
out = {
  up: nightWords({...base, up_at: '06:30'}),
  still: nightWords({...base, up_at: null, left_unseen: false}),
  unseen: nightWords({...base, up_at: null, left_unseen: true}),
};`, ctx);
console.log(JSON.stringify(ctx.out));
