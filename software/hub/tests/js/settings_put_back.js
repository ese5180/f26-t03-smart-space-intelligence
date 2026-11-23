// Runs settings-page.js's SettingsPage against stand-in fields, for tests/test_care_words.py (Codex's review 19B, B-081):
// a refusal that comes back after the cursor has moved on puts back its own field only.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8')
  .replace(/^import .*$/m, 'const confirmSafety = async () => true;')
  .replace(/^export /gm, '');

const fields = {};
const field = (id) => (fields[id] ??= {id, value: '', checked: false, addEventListener() {}, closest: () => null,
  after() {}, nextElementSibling: null, dataset: {}, textContent: '', disabled: false, placeholder: '', hidden: false});
const ctx = {
  console, JSON, Math, Number, Array, Object, Promise,
  document: {getElementById: field, activeElement: null, createElement: () => field(`made-${Math.random()}`)},
  fetch: () => new Promise((resolve) => { ctx.refuse = () => resolve({ok: false, json: async () => ({detail: [{msg: 'Value error, no'}]})}); }),
  out: null, refuse: null,
};
vm.createContext(ctx);
vm.runInContext(`${src}
(async () => {
  const page = new SettingsPage(() => {});
  const values = {notify: {}};   // every field the page fills, as the Hub sends them
  for (const [, path, type] of FIELDS) {
    const keys = path.split('.');
    let at = values;
    for (const key of keys.slice(0, -1)) at = (at[key] ??= {});
    at[keys[keys.length - 1]] = type === 'check' ? false : type === 'text' ? '' : 60;
  }
  values.room_name = 'Room 1';
  values.rest.night_from = '21:00';
  page.values = values;
  const room = document.getElementById('set-room-name');
  const from = document.getElementById('set-rest-from');
  room.value = 'Room 1!!';                       // changed, and sent
  const saving = page.change(room, 'room_name', 'text');
  await null;
  document.activeElement = from;                  // the cursor moves on, and another is typed in
  from.value = '22:4';
  refuse();                                       // the refusal comes back late
  await saving;
  out = {room: room.value, from: from.value};
  // the same field typed in again while its first value is being refused (Codex's review 22C)
  from.value = '23:00';
  const again = page.change(from, 'rest.night_from', 'text');
  await null;
  from.value = '22:4';
  refuse();
  await again;
  out.same_field = from.value;
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
