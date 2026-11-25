// Runs app.js's own loadTimeline, loadAlerts and replayVersionHeard against stand-ins, for tests/test_rooms.py (review of P3P): the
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

function versions() {
  if (!/^function replayVersionHeard\b/m.test(src)) return 'no replayVersionHeard';   // a page before it: the rest still runs
  const ctx = {lets: 0};
  vm.createContext(ctx);
  vm.runInContext(`function replayReset() { lets += 1; }\n${take('replayVersion')}\n${take('replayVersionHeard')}`, ctx);
  const after = [];
  // heard in states, and told; then a Hub started again (another start, its count 0 again); then told by one without
  for (const [version, told] of [['a.0', false], ['a.0', false], ['a.1', false], ['a.1', true], ['a.2', true],
                                 ['a.2', false], ['b.0', false], [null, true]]) {
    vm.runInContext(`replayVersionHeard(${JSON.stringify(version)}, ${told})`, ctx);
    after.push(ctx.lets);
  }
  return after;
}

async function alerts(chosenAgain) {
  const els = {};
  const ctx = {asks: [], selected: 'replay', alertsAsked: 0, alertRows: [],
               $: (id) => (els[id] ??= {id, value: '7', hidden: false, disabled: false, textContent: '', rows: null,
                                        replaceChildren(...rows) { this.rows = rows; }})};
  vm.createContext(ctx);
  vm.runInContext(`function fetch(url) { return new Promise(answer => asks.push(answer)); }
const document = {createElement: () => ({append() {}, addEventListener() {}})};
function concernRow(c) { return {began: c.what, what: c.what, asked: '', alarm: '', ended: '', answered: ''}; }
function span(s) { return String(s); }
function watchMoment() {}
${take('loadAlerts')}`, ctx);
  const old = vm.runInContext('loadAlerts()', ctx);
  if (chosenAgain) vm.runInContext('alertsAsked += 1', ctx);   // as selectSource does, on a reset
  ctx.asks[0]({ok: true, json: async () => [{what: 'Someone entered Bed', since_ms: 0, alarm_ms: 1, end_ms: null}]});
  await old;
  return {rows: ctx.alertRows.map((r) => r.what), table: (els['alert-rows']?.rows || []).length};
}

(async () => {
  process.stdout.write(JSON.stringify({late: await late(true), same: await late(false), versions: versions(),
                                       alertsLate: await alerts(true), alertsSame: await alerts(false)}));
})();
