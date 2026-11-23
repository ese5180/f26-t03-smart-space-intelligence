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
  // an older read failing after a later one was taken: stale, it says nothing (Codex's review P2C)
  page = made(room('old'));
  const failing = page.open();
  const taken = page.open();
  const [late, early] = answers.splice(0);
  early(ok(room('new')));
  out.stale_failure = {later: await taken};
  late({ok: false, json: async () => ({detail: 'busy'})});
  out.stale_failure.earlier = await failing;
  // left with a draft while its read was on its way: the answer, come after, shows nothing on the page left
  page = made(room('draft'));
  page.editor.dirty = true;
  let shown = 0, staged = 0;
  page.editor.show = () => { shown += 1; };
  page.editor.hide = () => {};
  page.stage.setShape = () => { staged += 1; };
  page.showSaved = () => {};
  const leaving = page.open();
  page.close();
  answers.shift()(ok(room('saved')));
  out.left = {read_it: await leaving, shown, staged};
  // with no draft, the newer room taken here, then left: the stage shows it (Codex's review P2D, B-132)
  page = made(room('A'));
  page.editor.hide = () => {};
  let onStage = 'A';
  page.stage.setShape = (shape) => { onStage = shape ? shape.name : 'sample'; };
  page.stage.setRadar = () => {};
  page.stage.radar = {};
  const newer = page.open();
  answers.shift()(ok(room('B')));
  await newer;
  page.close();
  out.left_clean = {editor: page.editor.shape.name, stage: onStage};
  // left before its first read came: the stage keeps the room it had, not the sample room (Codex's review P2E)
  page = made(null);
  page.custom = null;
  page.editor.hide = () => {};
  onStage = 'A';
  page.stage.setShape = (shape) => { onStage = shape ? shape.name : 'sample'; };
  page.stage.setRadar = () => {};
  page.stage.radar = {};
  const first_read = page.open();
  page.close();
  answers.shift()(ok(room('B')));
  out.left_unread = {read_it: await first_read, stage: onStage};
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
