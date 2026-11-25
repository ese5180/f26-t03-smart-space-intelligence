// Runs app.js's own careWords for a live, a practice and a replay source, for tests/test_care_words.py (B-034).
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');

function take(name) {
  const start = src.search(new RegExp(`^(function ${name}\\b|const ${name}\\b)`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  // to the next top-level line that closes: "}" or "};" at column 0
  const rest = src.slice(start);
  const end = rest.search(/^\}[;]?\s*$/m);
  return rest.slice(0, end + rest.slice(end).indexOf('\n'));
}

const parts = ['span', 'REST_WORDS', 'SOURCE_LABEL', 'careWords', 'goAndLook', 'ifFine', 'roomCareWords', 'toldWords', 'staleWords'];
const code = parts.map((p) => (p === 'SOURCE_LABEL' ? src.match(/^const SOURCE_LABEL = .*$/m)[0] : take(p))).join('\n');
const ctx = {hub: {staff: {ways: ['email'], practice: false}}, Date, Math, result: null, hubLostMs: null, lost: null};
vm.createContext(ctx);
vm.runInContext(`${code}\nresult = [
  careWords({stage: 'alert', floor: true, still_s: 60}, {kind: 'gateway', told: {since_ms: Date.now(), times: 1}, alert_state: 'sent'}),
  careWords({stage: 'alert', floor: true, still_s: 60}, {kind: 'simulator'}),
  careWords({stage: 'alert', floor: true, still_s: 60}, {kind: 'replay'}),
  careWords({stage: 'check', floor: true, still_s: 20}, {kind: 'replay'}),
  careWords({stage: 'alert', voice: 'help', track: null, still_s: 5}, {kind: 'replay'}),
];
hubLostMs = 1000;
lost = careWords({stage: 'alert', floor: true, still_s: 60}, {kind: 'gateway', told: {since_ms: Date.now(), times: 1}});
const lostReplay = careWords({stage: 'alert', floor: true, still_s: 60}, {kind: 'replay'});
const lostReplayNote = staleWords({kind: 'replay'});
const lostNote = staleWords({kind: 'gateway'});
hubLostMs = null;
result.push(lost, {...lostReplay, stale: lostReplayNote}, {stale: lostNote});`, ctx);
for (const words of ctx.result) console.log(JSON.stringify(words));
