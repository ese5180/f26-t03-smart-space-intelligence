// Runs app.js's own loadTimeline and replayResetsHeard against stand-ins, for tests/test_rooms.py (review of P3P): the
// answer asked before the replay was let go of, coming after, is not shown; a reset missed is seen in the next state.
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

async function late(chosenAgain) {
  const ctx = {asks: [], shown: [], selected: 'replay', selects: 1, timeline: []};
  vm.createContext(ctx);
  vm.runInContext(`${take('TIMELINE_LIMIT')}
function fetch(url) { return new Promise(answer => asks.push(answer)); }
function renderEvents() {}
function renderRecent() { shown.push(timeline.slice()); }
${take('loadTimeline')}`, ctx);
  const old = vm.runInContext('loadTimeline()', ctx);
  if (chosenAgain) vm.runInContext('selects += 1', ctx);   // as selectSource does, on a reset
  ctx.asks[0]({ok: true, json: async () => ['Someone entered Bed']});
  await old;
  return {timeline: ctx.timeline, shown: ctx.shown};
}

function resets() {
  if (!/^function replayResetsHeard\b/m.test(src)) return 'no replayResetsHeard';   // a page before it: the rest still runs
  const ctx = {lets: 0};
  vm.createContext(ctx);
  vm.runInContext(`function replayReset() { lets += 1; }\n${take('replayResets')}\n${take('replayResetsHeard')}`, ctx);
  const after = [];
  for (const [count, told] of [[0, false], [0, false], [1, false], [1, true], [2, true], [2, false], [undefined, true]]) {
    vm.runInContext(`replayResetsHeard(${count}, ${told})`, ctx);
    after.push(ctx.lets);
  }
  return after;
}

(async () => {
  process.stdout.write(JSON.stringify({late: await late(true), same: await late(false), resets: resets()}));
})();
