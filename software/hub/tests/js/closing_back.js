// Runs closing.js's Closing against a stand-in page, for tests/test_care_words.py (Codex's review 19B, B-076): looks
// for the Hub coming back, answered late, after Back.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8').replace(/^export /gm, '');

const els = {};
const el = (id) => (els[id] ??= {id, hidden: true, dataset: {}, textContent: '', returnValue: '', addEventListener() {},
  replaceChildren() {}, showModal() {}});
const ctx = {
  console, JSON, Object, Promise, String,
  document: {getElementById: el, createElement: () => ({})},
  answers: [], ticks: [], out: [],
  page: {open: 1},   // what the port answers: the Hub's own, or another program's page
  fetch: () => new Promise((resolve) => ctx.answers.push(() => resolve({ok: true, json: async () => {
    if (ctx.page === null) throw new SyntaxError('not JSON');
    return ctx.page;
  }}))),
  setInterval: (fn) => { ctx.ticks.push(fn); return ctx.ticks.length; },
  clearInterval: () => {},
  setTimeout: () => 0, clearTimeout: () => {},
};
vm.createContext(ctx);
vm.runInContext(`${src}
(async () => {
  const closing = new Closing(() => false, () => {});
  const screen = document.getElementById('closed-screen');
  closing.gone();                     // closed, and looking
  const tick = ticks[ticks.length - 1];
  tick();                             // one look goes out
  tick();                             // the next comes round while it is in the air
  out.push({looks_in_the_air: answers.length});
  answers[0]();                       // the Hub is there
  for (let i = 0; i < 20; i++) await null;
  out.push({after_first: screen.hidden === false ? 'shown' : 'hidden', title: document.getElementById('closed-title').textContent});
  closing.back();                     // Back
  for (const answer of answers.slice(1)) answer();   // anything else in the air answers now
  tick();
  for (const answer of answers.slice(1)) answer();
  for (let i = 0; i < 20; i++) await null;
  out.push({after_back: screen.hidden ? 'hidden' : 'shown'});
  // another program on the port, answering 200 with a page of its own (Codex's review 22C)
  page = null;
  const other = new Closing(() => false, () => {});
  other.gone();
  const before = answers.length;
  ticks[ticks.length - 1]();
  answers[before]();
  for (let i = 0; i < 20; i++) await null;
  out.push({other_program: document.getElementById('closed-title').textContent});
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
