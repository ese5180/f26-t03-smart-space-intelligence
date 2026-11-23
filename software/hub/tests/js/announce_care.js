// Runs app.js's own announceCare against a stand-in page, for tests/test_care_words.py (Codex's review 19B, B-083):
// what the screen reader's region is given, write by write.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');

function take(name) {
  const start = src.search(new RegExp(`^(function ${name}\\b|const ${name}\\b|let ${name}\\b)`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  const rest = src.slice(start);
  if (rest.startsWith('let ') || /^const \w+ = [^{\n]*;$/m.test(rest.split('\n')[0])) return rest.split('\n')[0];
  const end = rest.search(/^\}[;]?\s*$/m);
  return rest.slice(0, end + rest.slice(end).indexOf('\n'));
}

const parts = ['span', 'REST_WORDS', 'careWords', 'goAndLook', 'ifFine', 'roomCareWords', 'toldWords', 'staleWords',
  'liveConcerns', 'gatewayName', 'announcedKey', 'announceCare'];
const code = [src.match(/^const SOURCE_LABEL = .*$/m)[0], ...parts.map(take)].join('\n');
const writes = [];
const region = {set textContent(text) { writes.push(text); }, get textContent() { return writes[writes.length - 1] ?? ''; }};
const card = {hidden: false};
const ctx = {
  hub: null, page: 'home', hubLostMs: null, Date, Math, JSON, console, writes,
  $: (id) => ({'care-announce': region, care: card}[id]),
  setTimeout: (fn) => fn(),   // at once here: the order of the writes is what is looked at
};
vm.createContext(ctx);
vm.runInContext(`${code}
const told = {since_ms: Date.now(), times: 1};
function room(id, stage, since) {
  return {id, kind: 'gateway', connected: true, told, care: stage ? {stage, floor: true, track: 1, still_s: 60, since_ms: since} : null};
}
const out = [];
function step(name, gateways, selected) {
  hub = {staff: {ways: ['email'], practice: false}, gateways};
  writes.length = 0;
  announceCare(gateways.find((g) => g.id === selected));
  out.push({name, writes: [...writes]});
}
// one room, its alarm on the card and on the bar, drawn twice
step('first', [room('gw-1', 'alert', 1000)], 'gw-1');
step('again', [room('gw-1', 'alert', 1000)], 'gw-1');
step('over', [room('gw-1', null)], 'gw-1');
step('a new one, the same words', [room('gw-1', 'alert', 9000)], 'gw-1');
step('its check, then its alarm', [room('gw-1', 'check', 20000)], 'gw-1');
step('its alarm', [room('gw-1', 'alert', 20000)], 'gw-1');
// two rooms: a check on the card, another room's alarm on the bar
step('two rooms', [room('gw-1', 'check', 30000), {...room('gw-2', 'alert', 31000), board: {name: 'Room 12'}}], 'gw-1');
// on Practice, its alarm on the card, and then a real room's (Codex's review 22C)
const practice = {...room('sim', 'alert', 40000), kind: 'simulator'};
step('practice', [practice], 'sim');
step('practice, then a real alarm', [practice, room('gw-1', 'alert', 41000)], 'sim');
`, ctx);
for (const line of vm.runInContext('out', ctx)) console.log(JSON.stringify(line));
