// Runs app.js's own toldWords for each thing known of the room's current alarm's message, for
// tests/test_care_words.py (review of P3AM: with no answer yet, the card said staff had been told).
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');

function take(name) {
  const start = src.search(new RegExp(`^function ${name}\\b`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  const rest = src.slice(start);
  const end = rest.search(/^\}\s*$/m);
  return rest.slice(0, end + 1);
}

const ctx = {hub: {staff: {ways: ['ntfy', 'webhook'], practice: false}}, Date, Math, result: null};
vm.createContext(ctx);
const told = (times) => ({since_ms: Date.now() - 90_000, times});
vm.runInContext(`${take('span')}\n${take('toldWords')}\nresult = {
  trying: toldWords({kind: 'gateway', told: ${JSON.stringify(told(2))}, alert_state: 'trying', staff_last: null}),
  unknown: toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}}),
  sent: toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}, alert_state: 'sent', staff_last: {failed: [], all_failed: false}}),
  sent_again: toldWords({kind: 'gateway', told: ${JSON.stringify(told(3))}, alert_state: 'sent', staff_last: {failed: [], all_failed: false}}),
  partly: toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}, alert_state: 'sent', staff_last: {failed: ['webhook'], all_failed: false}}),
  latest_lost: toldWords({kind: 'gateway', told: ${JSON.stringify(told(2))}, alert_state: 'sent', staff_last: {failed: ['ntfy', 'webhook'], all_failed: true}}),
  failed: toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}, alert_state: 'failed', staff_last: {failed: ['ntfy', 'webhook'], all_failed: true}}),
  none: toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}, alert_state: 'none', staff_last: null}),
  practice: toldWords({kind: 'simulator', told: ${JSON.stringify(told(1))}, alert_state: 'sent'}),
};
hub = {staff: {ways: [], practice: true}};
result.sent_then_removed = toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}, alert_state: 'sent', staff_last: {failed: [], all_failed: false}});
result.trying_then_removed = toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}, alert_state: 'trying', staff_last: null});
result.never_set = toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}, alert_state: 'none', staff_last: null});
result.unknown_unset = toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}});
hub = {staff: {ways: ['ntfy'], practice: true}};
result.none_then_added = toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}, alert_state: 'none', staff_last: null});
hub = null;
result.not_loaded = toldWords({kind: 'gateway', told: ${JSON.stringify(told(1))}, alert_state: 'trying'});`, ctx);
console.log(JSON.stringify(ctx.result));
