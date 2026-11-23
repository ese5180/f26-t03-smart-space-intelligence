// Runs room-page.js's RoomPage open() alone, on a stand-in editor and stage, for tests/test_review15.py (Codex's
// review P2B, B-082 and B-132): a refusal keeps the room shown; of two reads, the last asked is the one taken.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8')
  .replace(/^import .*$/gm, '')
  .replace(/^export /gm, '');
const ctx = {
  console, JSON, Math, Number, Array, Object, Promise, Error,
  ITEMS: {}, SAMPLE_ROOM: {}, SHAPES: {}, RoomEditor: class {}, ask: async () => true,
  bounds() {}, inside() {}, radarView() {}, signedArea() {},
  document: {getElementById: () => ({})},
  answers: [],
  fetch: () => new Promise((resolve) => ctx.answers.push(resolve)),
  out: {},
};
vm.createContext(ctx);
vm.runInContext(`${src}
const room = (name) => ({name, radar: {height: 2}});
function made(shape) {
  const page = Object.create(RoomPage.prototype);
  page.editor = {shape, dirty: false, load(s) { this.shape = s; }, show() {}, setRadar() {}};
  page.stage = {setShape() {}};
  page.render = () => {};
  page.sample = () => room('sample');
  page.custom = shape;
  return page;
}
const ok = (shape) => ({ok: true, json: async () => ({shape, radar: {height: 2}})});
async function settle() {
  for (let i = 0; i < 10; i++) await null;
}
(async () => {
  // a refusal, with its error as JSON: the saved room stays, and it was not read
  let page = made(room('saved'));
  const refused = page.open();
  answers.shift()({ok: false, json: async () => ({detail: 'busy'})});
  out.refused = {read_it: await refused, shown: page.editor.shape.name, kept: page.custom.name, note: page.note};
  // two reads, the later answered first
  page = made(room('old'));
  const first = page.open();
  const second = page.open();
  const [one, two] = answers.splice(0);
  two(ok(room('new')));
  await second;
  one(ok(room('old')));
  await first;
  out.crossed = {shown: page.editor.shape.name, kept: page.custom.name};
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
