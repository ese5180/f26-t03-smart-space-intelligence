// Runs voice-page.js's VoicePage open() and close() against stand-in fields and answers the test gives, for
// tests/test_review15.py (review C5-18, B-128): left before the answers came, no poll is left running.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8')
  .replace(/^import .*$/m, 'const confirmSafety = async () => true;')
  .replace(/^export /gm, '');
const fields = {};
const field = (id) => (fields[id] ??= {id, value: '', checked: false, addEventListener() {}, dataset: {}, textContent: '',
  hidden: false, disabled: false, replaceChildren() {}, append() {}, classList: {toggle() {}, add() {}, remove() {}}});
const ctx = {
  console, JSON, Math, Number, Array, Object, Promise,
  document: {getElementById: field, createElement: () => field(`made-${Math.random()}`)},
  answers: [],
  fetch: () => new Promise((resolve) => ctx.answers.push(() => resolve({ok: true, json: async () => ({voice: {}})}))),
  live: new Set(), made: 0,
  setInterval: () => { ctx.made += 1; ctx.live.add(ctx.made); return ctx.made; },
  clearInterval: (id) => ctx.live.delete(id),
  setTimeout: () => 0, clearTimeout: () => {},
  out: {},
};
vm.createContext(ctx);
vm.runInContext(`${src}
async function settle() {
  for (let i = 0; i < 10; i++) await null;
}
(async () => {
  const page = new VoicePage();
  page.fill = () => {};
  page.poll = async () => {};
  // left before the settings came
  const one = page.open();
  await settle();
  page.close();
  answers.shift()();
  await one;
  out.left_early = live.size;
  // opened, and opened again before the first was done, then left
  const two = page.open();
  await settle();
  const three = page.open();
  await settle();
  answers.shift()();
  answers.shift()();
  await two;
  await three;
  out.opened_twice = live.size;
  page.close();
  out.closed = live.size;
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
