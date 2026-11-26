// Runs app.js's own loadTimeline, loadAlerts, selectSource and replayVersionHeard against stand-ins, for tests/test_rooms.py (review of P3P): the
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

// Also runs against the old page, to check that the same delayed reply then loses the live event.
const mergeRecent = /^function mergeRecent\b/m.test(src) ? take('mergeRecent') : '';

async function late(chosenAgain) {
  const ctx = {asks: [], shown: [], selected: 'replay', selects: 1, timeline: []};
  vm.createContext(ctx);
  vm.runInContext(`${take('TIMELINE_LIMIT')}
function fetch(url) { return new Promise(answer => asks.push(answer)); }
function renderEvents() {}
function renderRecent() { shown.push(timeline.map((entry) => entry.text)); }
${mergeRecent}
${take('loadTimeline')}`, ctx);
  const old = vm.runInContext('loadTimeline()', ctx);
  if (chosenAgain) vm.runInContext('selects += 1', ctx);   // as selectSource does, on a reset
  ctx.asks[0]({ok: true, json: async () => [{id: 1, text: 'Someone entered Bed'}]});
  await old;
  return {timeline: ctx.timeline.map((entry) => entry.text), shown: ctx.shown};
}

async function recentWhileReading() {
  const ctx = {asks: [], selected: 'replay', selects: 1, timeline: [], events: [], page: 'home',
               HISTORY_EVENTS: new Set(), location: {host: 'localhost'}};
  class Socket {
    constructor() { this.listeners = {}; ctx.socket = this; }
    addEventListener(name, handle) { this.listeners[name] = handle; }
  }
  ctx.WebSocket = Socket;
  vm.createContext(ctx);
  vm.runInContext(`${take('TIMELINE_LIMIT')}
let liveSocket;
function fetch() { return new Promise((answer) => asks.push(answer)); }
function renderEvents() {} function renderRecent() {} function announce() {}
function shownInEvents() { return false; }
${mergeRecent}
${take('loadTimeline')}
${take('connect')}
connect();`, ctx);

  const event = (id, text = '', gateway = 'replay') => ({id, text, gateway, kind: 'flag'});
  const push = (entry) => ctx.socket.listeners.message({data: JSON.stringify({type: 'timeline', entry})});
  const old = vm.runInContext('loadTimeline()', ctx);
  let readOld;
  ctx.asks[0]({ok: true, json: () => new Promise((done) => { readOld = done; })});
  for (let i = 0; i < 10; i++) await null;
  push(event(301, 'live'));
  push(event(999, 'another room', 'gw-other'));
  const current = vm.runInContext('loadTimeline()', ctx);
  const stored = Array.from({length: 300}, (_, i) => event(i + 1));
  ctx.asks[1]({ok: true, json: async () => [...stored.slice(1), event(301, 'read')]});
  await current;
  readOld(stored);
  await old;
  const afterReplies = {first: ctx.timeline[0].id, last: ctx.timeline.at(-1), count: ctx.timeline.length};
  push(event(302, 'newer'));
  push(event(300, 'repeated'));
  const afterPushes = {first: ctx.timeline[0].id, last: ctx.timeline.at(-1), count: ctx.timeline.length,
                       copies: ctx.timeline.filter((entry) => entry.id === 300).length};
  return {afterReplies, afterPushes};
}

function versions() {
  if (!/^function replayVersionHeard\b/m.test(src)) return 'no replayVersionHeard';   // a page before it: the rest still runs
  const ctx = {lets: 0};
  vm.createContext(ctx);
  const before = /^const NO_VERSION\b/m.test(src) ? take('NO_VERSION') : '';
  vm.runInContext(`function replayReset() { lets += 1; }\n${before}\n${take('replayVersion')}\n${take('replayVersionHeard')}`, ctx);
  const after = [];
  // heard in states, and told; then a Hub started again (another start, its count 0 again); then told by one without
  // then a Hub before versions in states (once), and again; another Hub; back to one before; told by one before
  for (const [version, told] of [['a.0', false], ['a.0', false], ['a.1', false], ['a.1', true], ['a.2', true],
                                 ['a.2', false], ['b.0', false], [null, true], [null, false], [null, false],
                                 ['c.0', false], [null, false], [null, true]]) {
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

async function chosen(failing) {
  // a room chosen on History's Alerts with Recent's answer failing: History and Alerts are still asked for
  const els = {};
  const ctx = {asks: [], calls: [], selected: 'gw-1', page: 'history', selects: 0, timeline: [], events: [], eventsOf: 'gw-1|all',
               eventsBehind: false, eventsPaged: false, eventsCaught: null, eventsAsked: 0, alertsAsked: 0, rate: [],
               RATE_SECONDS: 60, stage: {clear() {}},
               $: (id) => (els[id] ??= {id, value: 'all', hidden: false})};
  vm.createContext(ctx);
  vm.runInContext(`${take('TIMELINE_LIMIT')}
function fetch(url) { return ${failing === 'fetch' ? "Promise.reject(new TypeError('Failed to fetch'))" : failing === 'hang' ? 'new Promise(() => {})' : "Promise.resolve({ok: true, json: async () => { throw new SyntaxError('bad'); }})"}; }
function clearAlerts() { calls.push('cleared'); }
function render() {} function renderEvents() {} function renderRecent() {} function loadRecordings() {} function loadHistory() {}
function loadDevices() {} function loadEvents() { calls.push('events'); } function loadAlerts() { calls.push('alerts'); }
${take('loadTimeline')}
${take('selectSource')}`, ctx);
  let threw = false;
  const going = vm.runInContext("selectSource('gw-2')", ctx);
  if (failing === 'hang') {   // Recent never answers: what is asked for meanwhile
    for (let i = 0; i < 30; i++) await null;
    return {threw, calls: ctx.calls};
  }
  try {
    await going;
  } catch {
    threw = true;
  }
  return {threw, calls: ctx.calls};
}

async function histories() {
  // a room's device history asked for, another room chosen, then the first's answer: not shown on the second
  const ctx = {asks: [], shown: [], selected: 'gw-1', selects: 1, history: [], REPLAY_TAB: 'replay'};
  vm.createContext(ctx);
  vm.runInContext(`function fetch(url) { return new Promise(answer => asks.push(answer)); }
function current() { return selected; }
function renderDetail(room) { shown.push([room, history.slice()]); }
${take('loadHistory')}`, ctx);
  const first = vm.runInContext('loadHistory()', ctx);
  let read;
  ctx.asks[0]({ok: true, json: () => new Promise((done) => { read = done; })});   // gw-1's headers, its body to come
  for (let i = 0; i < 10; i++) await null;
  vm.runInContext("selected = 'gw-2'; selects += 1", ctx);
  const second = vm.runInContext('loadHistory()', ctx);
  ctx.asks[1]({ok: true, json: async () => ['gw-2 board']});
  await second;
  read(['gw-1 board']);
  await first;
  return {history: ctx.history, shown: ctx.shown};
}

(async () => {
  process.stdout.write(JSON.stringify({late: await late(true), same: await late(false), versions: versions(),
                                       recent: await recentWhileReading(),
                                       alertsLate: await alerts(true), alertsSame: await alerts(false),
                                       failedFetch: await chosen('fetch'), failedRead: await chosen('json'),
                                       hanging: await chosen('hang'), histories: await histories()}));
})();
