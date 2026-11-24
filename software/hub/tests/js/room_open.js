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
  page.editor = {shape, dirty: false, load(s) { this.shape = s; }, markSaved() {}, matches: () => false, show() {},
                 setRadar() {}};
  page.stage = {radar: {height: 2}, setShape() {}, setRadar() {}};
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
  // the room read is told to the app, with the number the app gave the read; leaving leaves the stage to the app,
  // which shows the room it last confirmed (Codex's reviews P2D to P2F, B-132)
  page = made(room('A'));
  page.editor.hide = () => {};
  let onStage = 'A', numbered = 0;
  const told = [];
  page.stage.setShape = (shape) => { onStage = shape ? shape.name : 'sample'; };
  page.numberRead = () => ++numbered;
  page.confirmed = (shape, radar, asked) => told.push([shape.name, asked]);
  const newer = page.open();
  answers.shift()(ok(room('B')));
  await newer;
  const here = onStage;   // taken here, it is under the editor (Codex's review P2J)
  onStage = 'kept';
  page.close();
  out.left_clean = {told: told.slice(), here, stage: onStage};
  onStage = 'A';
  // left before its read came: nothing told, the stage as it was (Codex's review P2E)
  told.length = 0;
  const unread = page.open();
  page.close();
  answers.shift()(ok(room('C')));
  out.left_unread = {read_it: await unread, told: told.slice(), stage: onStage};
  // saved here: what the Hub says it saved is told to the app, numbered as it says so (Codex's review P2G)
  told.length = 0;
  page.editor.shape = room('mine');
  const saving = page.save();
  answers.shift()({ok: true, json: async () => ({shape: room('mine')})});
  await saving;
  out.saved = told.slice();
  // what is told with it: a drawn room's radar, its height the one entered from now; the sample room none, the height
  // confirmed kept (Codex's review P2H, B-132)
  const heights = [];
  page.confirmed = (shape, radar, asked) => heights.push([shape?.name ?? null, radar?.height ?? null]);
  page.stage.setRadar = () => {};
  page.stage.radar = {};
  page.editor.shape = {name: 'tall', radar: {height: 2.35}};
  const tall = page.save();
  answers.shift()({ok: true, json: async () => ({shape: {name: 'tall', radar: {height: 2.35}}})});
  await tall;
  const entered = page.height;
  const sample = page.useSample();
  await settle();
  answers.shift()({ok: true, json: async () => ({shape: null})});
  await sample;
  const back = page.bringBack();
  await settle();
  answers.shift()({ok: true, json: async () => ({shape: {name: 'back', radar: {height: 2}}})});
  await back;
  out.heights = {told: heights, entered, now: page.height};
  // a read asked before a save, come after it: refused by the app, it changes nothing here (Codex's review P2H)
  page = made(room('A'));
  page.editor.load = function (shape) { this.shape = shape; this.dirty = false; };
  let confirmedUpTo = 0;
  numbered = 0;
  page.numberRead = () => ++numbered;
  page.confirmed = (shape, radar, asked) => {
    if (asked <= confirmedUpTo) return false;
    confirmedUpTo = asked;
    return true;
  };
  const before = page.open();
  page.editor.shape = room('B');
  page.editor.dirty = true;
  const saving_b = page.save();
  answers[1]({ok: true, json: async () => ({shape: room('B')})});
  await saving_b;
  answers[0](ok(room('A')));
  answers.length = 0;
  out.read_before_save = {read_it: await before, editor: page.editor.shape.name, kept: page.custom.name,
                          dirty: page.editor.dirty, note: page.note};
  // and failing after it: 'Saved.' stays, and it was read (Codex's review P2I)
  const failing_late = page.open();
  page.editor.shape = room('C');
  page.editor.dirty = true;
  const saving_c = page.save();
  answers[1]({ok: true, json: async () => ({shape: room('C')})});
  await saving_c;
  answers[0]({ok: false, json: async () => ({detail: 'busy'})});
  answers.length = 0;
  out.failed_after_save = {read_it: await failing_late, editor: page.editor.shape.name, note: page.note};
  // opened first thing, the app's own read, asked after, answered first: the page takes the room it confirmed, its
  // editor not left empty (Codex's review P2I, B-132)
  page = made(null);
  page.custom = undefined;
  confirmedUpTo = 0;
  numbered = 0;
  page.numberRead = () => ++numbered;
  page.confirmed = (shape, radar, asked) => {
    if (asked <= confirmedUpTo) return false;
    confirmedUpTo = asked;
    return true;
  };
  page.latest = () => ({shape: {name: 'B', radar: {height: 2.2}}, radar: {height: 2.2}, previous: true});
  const first_thing = page.open();
  page.confirmed({name: 'B'}, {height: 2.2}, ++numbered);   // the app's read, answered first
  answers.shift()(ok(room('B')));
  out.app_first = {read_it: await first_thing, editor: page.editor.shape?.name ?? null, kept: page.custom?.name ?? null,
                   height: page.height, previous: page.previous};
  // opened first thing, either answered first: the room under the editor is the room in it, at the height read
  // (Codex's review P2J, B-132: the Room page's read first, the sample room stayed under the editor)
  const scene = () => ({
    radar: {height: 1.63}, shown: 'sample',
    setShape(shape) { this.shown = shape ? shape.name : 'sample'; this.radar = shape?.radar ?? {height: 1.63}; },
    setRadar(radar) { this.radar = radar; },
  });
  const high = (name) => ({name, radar: {height: 2.35}});
  const orders = {};
  for (const order of ['room_first', 'app_first']) {
    page = made(null);
    page.custom = undefined;
    page.stage = scene();
    let upTo = 0, n = 0;
    page.numberRead = () => ++n;
    page.confirmed = (shape, radar, asked) => {
      if (asked <= upTo) return false;
      upTo = asked;
      return true;
    };
    page.latest = () => ({shape: high('B'), radar: {height: 2.35}, previous: false});
    const opening = page.open();
    if (order === 'app_first') page.confirmed(high('B'), {height: 2.35}, ++n);
    answers.shift()({ok: true, json: async () => ({shape: high('B'), radar: {height: 2.35}})});
    await opening;
    orders[order] = {editor: page.editor.shape.name, under: page.stage.shown, height: page.stage.radar.height};
  }
  // and the sample room read: under the editor, the sample room at the height entered
  page = made(null);
  page.custom = undefined;
  page.stage = scene();
  const sample_read = page.open();
  answers.shift()({ok: true, json: async () => ({shape: null, radar: {height: 2.1}})});
  await sample_read;
  orders.sample = {editor: page.editor.shape.name, under: page.stage.shown, height: page.stage.radar.height};
  // saved here: under the editor at once, not left to the next read
  page.editor.open = true;
  page.editor.shape = high('C');
  const saving_here = page.save();
  answers.shift()({ok: true, json: async () => ({shape: high('C')})});
  await saving_here;
  orders.saved = {under: page.stage.shown, height: page.stage.radar.height};
  out.under_editor = orders;
  // a save answered late, a newer room confirmed since (Home left for, saved elsewhere, read there): refused, it sets
  // nothing, and the room is read again to tell which is the Hub's (Codex's review P2K, B-132)
  page = made(room('A'));
  page.stage = scene();
  let upToHere = 0, counted = 0, rereads = 0;
  page.numberRead = () => ++counted;
  page.confirmed = (shape, radar, asked) => {
    if (asked <= upToHere) return false;
    upToHere = asked;
    return true;
  };
  page.reread = () => { rereads += 1; };
  page.editor.open = true;
  page.editor.shape = high('B');
  const answeredLate = page.save();                    // numbered 1, as sent
  page.editor.open = false;                            // left for Home
  page.confirmed(high('C'), {height: 2.1}, ++counted);  // C saved elsewhere, read on Home: 2
  answers.shift()({ok: true, json: async () => ({shape: high('B')})});
  await answeredLate;
  const lateOut = {rereads, under: page.stage.shown};
  // answered in order, the page left: taken (the app shows it on Home), not under an editor not shown, not read again
  page.editor.shape = high('D');
  const inOrder = page.save();
  answers.shift()({ok: true, json: async () => ({shape: high('D')})});
  await inOrder;
  out.late_save = {...lateOut, then: {rereads, under: page.stage.shown, confirmed: upToHere}};
  // staying on Room: a save answered late, refused, leaves the draft made since and its undo; one taken keeps the
  // changes made since it was sent over it, still to save (Codex's review P2L, B-132)
  const drafting = (shape) => ({
    shape, saved: JSON.stringify(shape), past: [], open: true,
    get dirty() { return JSON.stringify(this.shape) !== this.saved; },
    load(s) { this.shape = JSON.parse(JSON.stringify(s)); this.saved = JSON.stringify(this.shape); this.past = []; },
    markSaved(s) { this.saved = JSON.stringify(s); },
    matches(s) { return JSON.stringify(this.shape) === JSON.stringify(s); },
    change(s) { this.past.push(JSON.stringify(this.shape)); this.shape = s; },
    show() {}, hide() {}, setRadar() {},
  });
  const with_items = (name, items) => ({name, radar: {height: 2.35}, items});
  page = made(with_items('A', []));
  page.editor = drafting(with_items('A', []));
  page.stage = scene();
  upToHere = 0;
  counted = 0;
  rereads = 0;
  page.numberRead = () => ++counted;
  page.confirmed = (shape, radar, asked) => {
    if (asked <= upToHere) return false;
    upToHere = asked;
    return true;
  };
  page.reread = () => { rereads += 1; };
  page.editor.change(with_items('B', []));
  const sentB = page.save();                                 // 1, as sent
  page.confirmed(with_items('B', []), {height: 2.35}, ++counted);   // the Hub's notice of it, read: 2
  page.editor.change(with_items('B', ['bed']));              // a bed added since
  answers.shift()({ok: true, json: async () => ({shape: with_items('B', [])})});
  await sentB;
  const refused_kept = {items: page.editor.shape.items, undo: page.editor.past.length, dirty: page.editor.dirty,
                        kept: page.custom.name, rereads};
  // taken: a chair added after it was sent stays over the room saved, still to save; taken away, nothing is
  page.editor.change(with_items('C', []));
  const sentC = page.save();
  page.editor.change(with_items('C', ['chair']));
  answers.shift()({ok: true, json: async () => ({shape: with_items('C', [])})});
  await sentC;
  const taken_kept = {items: page.editor.shape.items, undo: page.editor.past.length, dirty: page.editor.dirty,
                      kept: page.custom.name, under: page.stage.shown};
  page.editor.change(with_items('C', []));
  taken_kept.clean_again = !page.editor.dirty;
  // gone back to the sample room, refused: the drawn room and its draft stay
  page.numberRead = () => 1;   // numbered before what was taken
  const backSample = page.useSample();
  await settle();
  answers.shift()({ok: true, json: async () => ({shape: null})});
  await backSample;
  out.kept_edits = {refused: refused_kept, taken: taken_kept,
                    sample_refused: {kept: page.custom.name, items: page.editor.shape.items, rereads}};
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
