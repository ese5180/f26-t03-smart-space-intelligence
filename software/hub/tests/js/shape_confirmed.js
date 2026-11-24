// Takes app.js's loadShape(), roomConfirmed() and showConfirmedRoom() alone, for tests/test_review15.py (Codex's
// review P2F, B-132): the room confirmed is the one of the read asked last, here or by the Room page.
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');
function take(name) {
  const start = src.search(new RegExp(`^(async function ${name}\\b|function ${name}\\b|let ${name}\\b)`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  const rest = src.slice(start);
  const first = rest.split('\n')[0];
  if (/^let \w+ = [^{]*;/.test(first)) return first;
  const end = rest.search(/^\}\s*$/m);
  return rest.slice(0, end + 1);
}
const room = (name) => ({name});
const ctx = {
  console, JSON, Promise, Error, room, ROOM_API: '/api/rooms/default',
  stage: {shown: null, radar: {height: 2}, outline: null, sampleOutline: 's', setShape(shape) { this.shown = shape ? shape.name : 'sample'; this.radar = {height: 2}; }, setRadar(radar) { this.radar = radar; }},
  held: [], fetch: () => new Promise((resolve) => ctx.held.push(resolve)), page: 'home',
  out: {},
};
vm.createContext(ctx);
vm.runInContext(`${['shapeReads', 'savedShape', 'savedRadar', 'shapeKnown', 'shapeShown', 'savedPrevious', 'loadShape',
  'roomConfirmed', 'showConfirmedRoom', 'confirmedRoom', 'roomPageConfirmed'].map(take).join('\n')}
const answer = (shape) => ({ok: true, json: async () => ({shape, radar: {height: 2}})});
async function settle() {
  for (let i = 0; i < 10; i++) await null;
}
(async () => {
  // nothing read yet: leaving Room leaves the stage as it is
  stage.shown = 'A';
  showConfirmedRoom();
  out.none_read = stage.shown;
  // Room read A; then Home read B (a save elsewhere); Room entered again, its read on its way, and left
  roomConfirmed(room('A'), {height: 2}, ++shapeReads);
  const home = loadShape();
  held.shift()(answer(room('B')));
  await home;
  const again = ++shapeReads;   // the Room page's new read, not come: made stale by leaving
  showConfirmedRoom();
  out.left_again = {stage: stage.shown, saved: savedShape.name};
  // a read here asked before one by the Room page, answered after it: the older changes nothing
  const older = loadShape();
  roomConfirmed(room('C'), {height: 2}, ++shapeReads);
  held.shift()(answer(room('B')));
  await older;
  out.crossed = savedShape.name;
  // saved on the Room page (the Hub says D), a read asked before the save was answered coming after it: D stays, and
  // Home shows D on leaving at once (Codex's review P2G)
  const before = loadShape();
  roomConfirmed(room('D'), undefined, ++shapeReads);
  showConfirmedRoom();
  const at_once = stage.shown;
  held.shift()(answer(room('C')));
  await before;
  out.saved_then_left = {at_once, saved: savedShape.name, radar: savedRadar.height};
  // saved with the radar higher: left at once, Home has the new height; back to the sample room, the height stays
  // (Codex's review P2H, B-132)
  roomConfirmed(room('E'), {height: 2.35}, ++shapeReads);
  showConfirmedRoom();
  const higher = stage.radar.height;
  roomConfirmed(null, undefined, ++shapeReads);
  showConfirmedRoom();
  out.new_height = {higher, sample: [stage.shown, stage.radar.height]};
  // what the Room page is given to take, when the app's own read was answered first (Codex's review P2I)
  const read = loadShape();
  held.shift()({ok: true, json: async () => ({shape: room('F'), radar: {height: 2.2}, previous: true})});
  await read;
  out.latest = confirmedRoom();
  // a save on the Room page answered after it was left: Home shows it at once; one numbered before a read taken
  // since, it is refused and Home keeps its room (Codex's review P2K, B-132)
  page = 'home';
  stage.shown = 'C';
  const late = roomPageConfirmed(room('B'), {height: 2.35}, 1, false);
  const kept = stage.shown;
  const fresh = roomPageConfirmed(room('G'), {height: 2.2}, ++shapeReads, false);
  out.from_room_page = {late, kept, fresh, shown: stage.shown, height: stage.radar.height};
  page = 'room';
  roomPageConfirmed(room('H'), {height: 2.2}, ++shapeReads, false);
  out.from_room_page.on_room = stage.shown;   // there, the Room page sets the room under its editor
})().then(() => console.log(JSON.stringify(out)));
`, ctx);
