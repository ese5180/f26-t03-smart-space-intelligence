// Runs app.js's own replayReset against stand-ins, for tests/test_rooms.py (review of P3O): told the replay was reset,
// a page showing the replay chooses it again with History's list made nobody's; a page showing a room does nothing.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');

function take(name) {
  const start = src.search(new RegExp(`^(async function ${name}\\b|function ${name}\\b|const ${name}\\b|let ${name}\\b)`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  const rest = src.slice(start);
  const first = rest.split('\n')[0];
  if (/^(let|const) \w+ = [^{]*;/.test(first)) return first;
  const end = rest.search(/^\}[;]?\s*$/m);
  return rest.slice(0, end + rest.slice(end).indexOf('\n'));
}

const out = {};
for (const showing of ['replay', 'gw-1']) {
  const ctx = {chosen: [], selected: showing};
  vm.createContext(ctx);
  vm.runInContext(`${take('REPLAY_TAB')}\nlet eventsOf = 'replay|all';\nfunction selectSource(id) { chosen.push([id, eventsOf]); }\n${take('replayReset')}`, ctx);
  vm.runInContext('replayReset()', ctx);
  out[showing] = ctx.chosen;
}
process.stdout.write(JSON.stringify(out));
