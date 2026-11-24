// Runs room-page.js's RoomPage save() with room-editor.js's own RoomEditor, for tests/test_review15.py (Codex's review
// P2M, B-132): a room saved while it was being changed keeps the history made meanwhile, and the room the Hub sends back
// is the same room in another key order.
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const bare = (file) => fs.readFileSync(file, 'utf8').replace(/^import .*$/gm, '').replace(/^export /gm, '');
const page = bare(process.argv[2]);
const editor = bare(path.join(path.dirname(process.argv[2]), 'room-editor.js'));
const ctx = {
  console, JSON, Math, Number, Array, Object, Promise, Error,
  ITEMS: {}, SAMPLE_ROOM: {}, SHAPES: {}, ask: async () => true,
  bounds() {}, inside: () => true, radarView() {}, signedArea: () => 1, nearestOnWall() {}, stripLine() {}, wallsCross: () => false,
  document: {getElementById: () => ({})},
  answers: [],
  fetch: () => new Promise((resolve) => ctx.answers.push(resolve)),
  out: {},
};
vm.createContext(ctx);
vm.runInContext(`${editor}
${page}
const canvas = {addEventListener() {}, classList: {add() {}, remove() {}}};
const stage = {radar: {height: 2}, setShape() {}, setRadar() {}, fit: {center: [0, 0]}};
// the sample room as the page sends it, and as the Hub sends it back: the same values, the keys in another order
const sent = () => ({outline: [[0, 0], [4, 0], [4, 3], [0, 3]], radar: {x: 0, y: 0, heading: 0, height: 2.35},
                     openings: [], lights: [], items: []});
const back = () => ({outline: [[0, 0], [4, 0], [4, 3], [0, 3]], radar: {height: 2.35, heading: 0, x: 0, y: 0},
                     items: [], openings: [], lights: []});
function made() {
  const page = Object.create(RoomPage.prototype);
  page.stage = stage;
  page.editor = new RoomEditor(stage, canvas, () => {});
  page.editor.show = () => {};
  Object.defineProperty(page.editor, 'open', {value: true});
  page.render = () => {};
  page.sample = () => sent();
  let n = 0;
  page.numberRead = () => ++n;
  page.confirmed = () => true;
  return page;
}
(async () => {
  // from the sample room, the radar's height changed and saved; a chair added while it was out, then undone: the room is
  // the one saved, though the Hub's has its keys in another order
  let page = made();
  page.editor.load({...sent(), radar: {x: 0, y: 0, heading: 0, height: 2}});
  page.editor.setRadar({height: 2.35});
  const saving = page.save();
  page.editor.change(() => page.editor.shape.items.push({type: 'chair', x: 1, y: 1, turn: 0}));
  answers.shift()({ok: true, json: async () => ({shape: back()})});
  await saving;
  const with_chair = {dirty: page.editor.dirty, undo: page.editor.past.length};
  page.editor.undo();
  out.order = {with_chair, undone_clean: !page.editor.dirty};
  // changed and undone while it was out: the redo stays
  page = made();
  page.editor.load(sent());
  page.editor.setRadar({height: 2.2});
  const again = page.save();
  page.editor.change(() => page.editor.shape.items.push({type: 'bed', x: 2, y: 1, turn: 0}));
  page.editor.undo();
  answers.shift()({ok: true, json: async () => ({shape: {...back(), radar: {height: 2.2, heading: 0, x: 0, y: 0}}})});
  await again;
  const after_save = page.editor.future.length;
  // and the read the save's own notice brings, the same room in the Hub's order: the redo still stays (Codex's P2N)
  page.custom = page.editor.shape;
  const notice = page.open();
  answers.shift()({ok: true, json: async () => ({shape: {...back(), radar: {height: 2.2, heading: 0, x: 0, y: 0}},
                                                 radar: {height: 2.2, heading: 0, x: 0, y: 0}})});
  await notice;
  out.redo = {redo: after_save, after_read: page.editor.future.length, dirty: page.editor.dirty};
  // a room saved elsewhere read with nothing changed here: loaded, its history begun again
  const elsewhere = page.open();
  answers.shift()({ok: true, json: async () => ({shape: {...back(), items: [{type: 'sofa', x: 3, y: 2, turn: 0}]},
                                                 radar: {height: 2.35, heading: 0, x: 0, y: 0}})});
  await elsewhere;
  out.redo.elsewhere = {items: page.editor.shape.items.length, redo: page.editor.future.length, dirty: page.editor.dirty};
  // nothing done while it was out: the room the Hub sent is loaded, the history begun again from it, as before
  page = made();
  page.editor.load(sent());
  page.editor.setRadar({height: 2.1});
  const plain = page.save();
  answers.shift()({ok: true, json: async () => ({shape: {...back(), radar: {height: 2.1, heading: 0, x: 0, y: 0}}})});
  await plain;
  out.plain = {undo: page.editor.past.length, dirty: page.editor.dirty, height: page.editor.shape.radar.height};
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
