// Runs closing.js's Closing against a stand-in page, for tests/test_care_words.py (Codex's reviews 19B, 22C and 23C,
// B-076): looks for the Hub coming back, answered late, after Back, by another program, or never to the end.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8').replace(/^export /gm, '');

const els = {};
const el = (id) => (els[id] ??= {id, hidden: true, dataset: {}, textContent: '', returnValue: '', addEventListener() {},
  replaceChildren() {}, showModal() {}});
const ctx = {
  console, JSON, Object, Promise, String, AbortController,
  document: {getElementById: el, createElement: () => ({})},
  answers: [], ticks: [], timers: [], out: [],
  page: {open: 1},   // what the port answers: the Hub's own, another program's page (null), or a body never ended
  fetch: (url, options = {}) => new Promise((resolve, reject) => {
    const signal = options.signal;
    signal?.addEventListener('abort', () => reject(new Error('aborted')));
    ctx.answers.push(() => resolve({ok: true, json: () => new Promise((done, failed) => {
      signal?.addEventListener('abort', () => failed(new Error('aborted')));
      if (ctx.page === 'never') return;   // the body never ends
      if (ctx.page === null) failed(new SyntaxError('not JSON'));
      else done(ctx.page);
    })}));
  }),
  setInterval: (fn) => { ctx.ticks.push(fn); return ctx.ticks.length; },
  clearInterval: () => {},
  setTimeout: (fn) => { ctx.timers.push(fn); return ctx.timers.length; },
  clearTimeout: (n) => { ctx.timers[n - 1] = null; },
};
vm.createContext(ctx);
vm.runInContext(`${src}
async function settle() {
  for (let i = 0; i < 20; i++) await null;
}
(async () => {
  const closing = new Closing(() => false, () => {});
  const screen = document.getElementById('closed-screen');
  closing.gone();                     // closed, and looking
  const tick = ticks[ticks.length - 1];
  tick();                             // one look goes out
  tick();                             // the next comes round while it is in the air
  out.push({looks_in_the_air: answers.length});
  answers[0]();                       // the Hub is there
  await settle();
  out.push({after_first: screen.hidden === false ? 'shown' : 'hidden', title: document.getElementById('closed-title').textContent});
  closing.back();                     // Back
  for (const answer of answers.slice(1)) answer();   // anything else in the air answers now
  tick();
  for (const answer of answers.slice(1)) answer();
  await settle();
  out.push({after_back: screen.hidden ? 'hidden' : 'shown'});
  // another program on the port, answering 200 with a page of its own (Codex's review 22C)
  page = null;
  const other = new Closing(() => false, () => {});
  other.gone();
  let before = answers.length;
  ticks[ticks.length - 1]();
  answers[before]();
  await settle();
  out.push({other_program: document.getElementById('closed-title').textContent});
  // the first answer's body never ends (Codex's review 23C)
  page = 'never';
  const stuck = new Closing(() => false, () => {});
  stuck.gone();
  const look = ticks[ticks.length - 1];
  before = answers.length;
  look();
  answers[before]();
  await settle();
  for (let i = 0; i < 5; i++) look();   // round after round while it hangs
  const asked_while_hanging = answers.length - before;
  for (const fn of timers.splice(0)) if (fn) fn();   // its time is up
  await settle();
  page = {open: 0};
  look();
  answers[answers.length - 1]();
  await settle();
  out.push({hanging: {asked_while_hanging, title: document.getElementById('closed-title').textContent}});
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
